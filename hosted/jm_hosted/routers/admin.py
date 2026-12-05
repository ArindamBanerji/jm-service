"""Operator tenant provisioning and owner key management."""
# mypy: disable-error-code=type-arg
from __future__ import annotations

import os
import hmac
import secrets
from decimal import Decimal
from datetime import date, datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, insert, select, update
from dakshineshwari_common.auth import hash_key
from dakshineshwari_common.tenant import (create_tenant as provision_common,
                                           create_key as issue_common_key,
                                           revoke_key as revoke_common_key)
from jm_hosted.db.models import billing_accounts, checkout_intents, decisions, monthly_usage, spaces, tenants
from jm_hosted.billing.paddle import PaddleGateway
from jm_hosted.billing.tiers import next_month, tier, volume_qualified

from jm_hosted.models import TenantCreate
from jm_hosted.storage.postgres import PostgresStore

router = APIRouter()


class KeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str


class PlanChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: str
    writable_space: UUID | None = None
    committed_daily: int | None = None


class SpendCapChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spend_cap_usd: Decimal | None = Field(ge=0, max_digits=12, decimal_places=2)
    spend_cap_alert_pct: Decimal | None = Field(default=None, gt=0, le=1, max_digits=5, decimal_places=4)


def _store(request: Request) -> PostgresStore:
    store = request.app.state.store
    if store is None:
        raise HTTPException(503, "Database is unavailable")
    return cast(PostgresStore, store)


def _owner(request: Request, tenant_id: UUID) -> None:
    if getattr(request.state, "tenant_id", None) != str(tenant_id):
        raise HTTPException(404, "Tenant not found")
    if getattr(request.state, "key_role", None) != "owner":
        raise HTTPException(403, "Owner key required")


@router.post("/tenants", status_code=201)
async def create_tenant(payload: TenantCreate, request: Request) -> dict[str, str | bool]:
    expected = os.environ.get("OPERATOR_TOKEN", "")
    given = request.headers.get("authorization", "")
    if not expected or not hmac.compare_digest(given, f"Bearer {expected}"):
        raise HTTPException(401, "Operator credential required")
    pepper = os.environ.get("KEY_PEPPER", "")
    if not pepper:
        raise HTTPException(503, "Key pepper is unavailable")
    store = _store(request)
    token = secrets.token_urlsafe(32)
    try:
        tenant_id = await provision_common(store, payload.email, payload.zdr, hash_key(token, pepper))
    except IntegrityError:
        raise HTTPException(409, "Tenant already exists") from None
    return {"tenant_id": tenant_id, "zdr": payload.zdr, "owner_key": token}


@router.post("/tenants/{tenant_id}/keys", status_code=201)
async def create_key(tenant_id: UUID, payload: KeyCreate, request: Request) -> dict[str, str]:
    _owner(request, tenant_id)
    if payload.role not in {"owner", "scorer", "verifier"}:
        raise HTTPException(422, "Invalid role")
    pepper = os.environ.get("KEY_PEPPER", "")
    if not pepper:
        raise HTTPException(503, "Key pepper is unavailable")
    token = secrets.token_urlsafe(32)
    key_id = await issue_common_key(_store(request), str(tenant_id), hash_key(token, pepper), payload.role)
    return {"key_id": key_id, "api_key": token}


@router.delete("/tenants/{tenant_id}/keys/{key_id}", status_code=204)
async def revoke_key(tenant_id: UUID, key_id: UUID, request: Request) -> None:
    _owner(request, tenant_id)
    if not await revoke_common_key(_store(request), str(tenant_id), str(key_id)):
        raise HTTPException(404, "Key not found")


@router.get("/tenants/{tenant_id}/usage")
async def usage(tenant_id: UUID, request: Request) -> dict[str, str | int]:
    _owner(request, tenant_id)
    today = datetime.now(timezone.utc).date().replace(day=1)
    row = await _store(request).usage(str(tenant_id), today)
    return {"month": today.isoformat(), "scored": row["scored"] if row else 0,
            "verified": row["verified"] if row else 0}


@router.patch("/tenants/{tenant_id}/spend-cap")
async def change_spend_cap(tenant_id: UUID, payload: SpendCapChange, request: Request) -> dict[str, str | None]:
    _owner(request, tenant_id)
    store = _store(request)
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        values: dict[str, Any] = {"spend_cap_usd": payload.spend_cap_usd}
        if payload.spend_cap_alert_pct is not None:
            values["spend_cap_alert_pct"] = payload.spend_cap_alert_pct
        result = await session.execute(update(billing_accounts).where(
            billing_accounts.c.tenant_id == str(tenant_id)).values(**values))
        if getattr(result, "rowcount", 0) != 1:
            raise HTTPException(404, "Billing account not found")
        from jm_hosted.safety.audit import append
        await append(session, str(tenant_id), "SPEND_CAP_CHANGE")
    return {"spend_cap_usd": str(payload.spend_cap_usd) if payload.spend_cap_usd is not None else None,
            "spend_cap_alert_pct": str(payload.spend_cap_alert_pct) if payload.spend_cap_alert_pct is not None else None}


@router.post("/tenants/{tenant_id}/plan")
async def change_plan(tenant_id: UUID, payload: PlanChange, request: Request) -> dict[str, str]:
    _owner(request, tenant_id)
    if payload.plan not in {"explorer", "builder", "volume", "volume_full"}:
        raise HTTPException(422, "Invalid self-service plan")
    now = datetime.now(timezone.utc)
    effective = datetime.combine(next_month(now.date()), datetime.min.time(), tzinfo=timezone.utc)
    store = _store(request)
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
                                         .with_for_update())).mappings().one()
        if payload.plan == "explorer":
            if payload.writable_space is None:
                raise HTTPException(422, "Writable space required")
            owned = (await session.execute(select(spaces.c.id).where(spaces.c.tenant_id == str(tenant_id),
                                                                  spaces.c.id == str(payload.writable_space)))).scalar_one_or_none()
            if owned is None:
                raise HTTPException(404, "Space not found")
        if payload.plan in {"volume", "volume_full"}:
            start = datetime.combine(now.date() - timedelta(days=30), datetime.min.time(), tzinfo=timezone.utc)
            end = datetime.combine(now.date(), datetime.min.time(), tzinfo=timezone.utc)
            recent = (await session.execute(select(func.count()).select_from(decisions).where(
                decisions.c.tenant_id == str(tenant_id), decisions.c.scored_at >= start,
                decisions.c.scored_at < end))).scalar_one()
            if not volume_qualified(payload.committed_daily, recent):
                raise HTTPException(403, "Volume qualification required")
            if account["paddle_subscription_id"] is None:
                raise HTTPException(409, "Active subscription required")
        status = "pending_checkout" if payload.plan == "builder" and account["paddle_subscription_id"] is None else account["account_status"]
        when = None if status == "pending_checkout" else effective
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
            .values(pending_plan=payload.plan, effective_at=when, account_status=status,
                    writable_space=str(payload.writable_space) if payload.plan == "explorer" else account["writable_space"]))
        from jm_hosted.safety.audit import append
        await append(session, str(tenant_id), "TIER_CHANGE")
    return {"pending_plan": payload.plan, "effective_at": when.isoformat() if when else "after_signed_activation"}


def _gateway(request: Request) -> PaddleGateway:
    return cast(PaddleGateway, getattr(request.app.state, "paddle_gateway", None) or PaddleGateway())


@router.post("/tenants/{tenant_id}/checkout")
async def checkout(tenant_id: UUID, request: Request) -> dict[str, str]:
    _owner(request, tenant_id)
    store = _store(request)
    async with store.sessions() as session:
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id)))).mappings().one()
        tenant = (await session.execute(select(tenants).where(tenants.c.id == str(tenant_id)))).mappings().one()
    if account["pending_plan"] != "builder" or account["account_status"] != "pending_checkout":
        raise HTTPException(409, "No approved Builder checkout")
    gateway = _gateway(request)
    customer_id = tenant["paddle_customer_id"] or await gateway.create_customer(tenant["email"])
    if tenant["paddle_customer_id"] is None:
        async with store.sessions.begin() as session:
            await session.execute(update(tenants).where(tenants.c.id == str(tenant_id)).values(paddle_customer_id=customer_id))
    base_price = os.environ.get("PADDLE_BASE_PRICE_ID", "")
    if not base_price:
        raise HTTPException(503, "Paddle base price unavailable")
    transaction_id, url = await gateway.create_checkout(customer_id, str(tenant_id), base_price)
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        current = (await session.execute(select(billing_accounts.c.pending_plan).where(
            billing_accounts.c.tenant_id == str(tenant_id)))).scalar_one()
        if current != "builder":
            raise HTTPException(409, "Builder checkout no longer approved")
        await session.execute(insert(checkout_intents).values(transaction_id=transaction_id,
            tenant_id=str(tenant_id), customer_id=customer_id, price_id=base_price,
            created_at=datetime.now(timezone.utc)))
    return {"transaction_id": transaction_id, "checkout_url": url}


@router.post("/tenants/{tenant_id}/portal")
async def portal(tenant_id: UUID, request: Request) -> dict[str, str]:
    _owner(request, tenant_id)
    store = _store(request)
    async with store.sessions() as session:
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id)))).mappings().one()
        customer_id = (await session.execute(select(tenants.c.paddle_customer_id).where(
            tenants.c.id == str(tenant_id)))).scalar_one()
    if not customer_id or not account["paddle_subscription_id"]:
        raise HTTPException(409, "No active Paddle subscription")
    return {"portal_url": await _gateway(request).portal(customer_id, account["paddle_subscription_id"])}

