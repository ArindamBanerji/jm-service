"""Operator tenant provisioning and owner key management."""
# mypy: disable-error-code=type-arg
from __future__ import annotations

import hmac
import ipaddress
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from paddle_billing.Exceptions.ApiError import ApiError as PaddleApiError
from sqlalchemy.exc import IntegrityError
from sqlalchemy import delete, insert, select, update
from dakshineshwari_common.auth import hash_key
from dakshineshwari_common.tenant import (create_tenant as provision_common,
                                           create_key as issue_common_key,
                                           revoke_key as revoke_common_key)
from jm_hosted.db.models import billing_accounts, checkout_intents, log_entries, monthly_usage, tenants
from jm_hosted.billing.paddle import PaddleGateway, _record_plan, paddle_error_details
from jm_hosted.billing.tiers import next_month, paddle_price_id, tier

from jm_hosted.billing.metering import current_plan
from jm_hosted.models import TenantCreate
from jm_hosted.storage.postgres import PostgresStore

router = APIRouter()
_log = logging.getLogger("jm_hosted.billing")


class KeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str


class PlanChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: str


class TierOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str
    plan: str


class IPAllowlistUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cidrs: list[str]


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


def _operator(request: Request) -> None:
    expected = request.app.state.settings.operator_token
    given = request.headers.get("authorization", "")
    if not expected or not hmac.compare_digest(given, f"Bearer {expected}"):
        raise HTTPException(403, "Operator credential required")


class DrainLog(BaseModel):
    model_config = ConfigDict(extra="allow")
    timestamp: str
    message: str
    severity: str
    attrs: dict[str, Any]


@router.post("/admin/log-drain")
async def receive_log_drain(payload: list[DrainLog], request: Request) -> dict[str, str]:
    rows = []
    for entry in payload:
        raw = entry.model_dump(mode="json")
        attrs = entry.attrs
        rows.append({"severity": entry.severity, "message": entry.message,
                     "service": attrs.get("service") if isinstance(attrs.get("service"), str) else None,
                     "deployment_id": attrs.get("deployment_id") if isinstance(attrs.get("deployment_id"), str) else None,
                     "raw": raw})
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    async with _store(request).sessions.begin() as session:
        old_ids = select(log_entries.c.id).where(log_entries.c.received_at < cutoff).order_by(
            log_entries.c.received_at).limit(1000)
        await session.execute(delete(log_entries).where(log_entries.c.id.in_(old_ids)))
        if rows:
            await session.execute(insert(log_entries), rows)
    return {"status": "ok"}


@router.get("/admin/logs")
async def list_logs(request: Request, limit: int = Query(100, ge=1, le=1000),
                    severity: str | None = None, since: datetime | None = None,
                    until: datetime | None = None, service: str | None = None,
                    search: str | None = None) -> list[dict[str, Any]]:
    _operator(request)
    query = select(log_entries)
    if severity is not None:
        query = query.where(log_entries.c.severity == severity)
    if since is not None:
        query = query.where(log_entries.c.received_at >= since)
    if until is not None:
        query = query.where(log_entries.c.received_at <= until)
    if service is not None:
        query = query.where(log_entries.c.service == service)
    if search is not None:
        query = query.where(log_entries.c.message.ilike(f"%{search}%"))
    query = query.order_by(log_entries.c.received_at.desc(), log_entries.c.id.desc()).limit(limit)
    async with _store(request).sessions() as session:
        rows = (await session.execute(query)).mappings().all()
    return [dict(row) for row in rows]


async def provision_owner(request: Request, email: str, zdr: bool, *, key_prefix: str = "") -> tuple[str, str]:
    """Create a tenant and its first owner key in one store transaction."""
    pepper = request.app.state.settings.key_pepper
    token = key_prefix + secrets.token_urlsafe(32)
    tenant_id = await provision_common(_store(request), email, zdr, hash_key(token, pepper))
    return tenant_id, token


@router.post("/tenants", status_code=201)
async def create_tenant(payload: TenantCreate, request: Request) -> dict[str, str | bool]:
    expected = request.app.state.settings.operator_token
    given = request.headers.get("authorization", "")
    if not expected or not hmac.compare_digest(given, f"Bearer {expected}"):
        raise HTTPException(401, "Operator credential required")
    try:
        tenant_id, token = await provision_owner(request, payload.email, payload.zdr)
    except IntegrityError:
        raise HTTPException(409, "Tenant already exists") from None
    return {"tenant_id": tenant_id, "zdr": payload.zdr, "owner_key": token}


@router.post("/admin/set-tier")
async def set_tier(payload: TierOverride, request: Request) -> dict[str, str]:
    expected = request.app.state.settings.operator_token
    given = request.headers.get("authorization", "")
    if not expected or not hmac.compare_digest(given, f"Bearer {expected}"):
        raise HTTPException(401, "Operator credential required")
    if payload.plan not in {"free", "pro", "scale"}:
        raise HTTPException(422, "Invalid plan")
    try:
        tenant_id = str(UUID(payload.tenant_id))
    except ValueError:
        raise HTTPException(404, "Tenant not found") from None
    store = _store(request)
    async with store.sessions.begin() as session:
        found = (await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id)
                                       .with_for_update())).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Tenant not found")
        previous_plan = await current_plan(session, tenant_id, datetime.now(timezone.utc))
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                              .values(account_status="active", pending_plan=None, effective_at=None))
        await _record_plan(session, tenant_id, payload.plan)
        from jm_hosted.safety.audit import append
        await append(session, tenant_id, "OPERATOR_TIER_OVERRIDE")
    return {"tenant_id": tenant_id, "plan": payload.plan, "previous_plan": previous_plan}


@router.get("/tenants/{tenant_id}/ip-allowlist")
async def get_ip_allowlist(tenant_id: UUID, request: Request) -> dict[str, Any]:
    _owner(request, tenant_id)
    async with _store(request).sessions() as session:
        cidrs = (await session.execute(select(billing_accounts.c.allowed_cidrs).where(
            billing_accounts.c.tenant_id == str(tenant_id)))).scalar_one_or_none()
    values = cidrs or []
    return {"tenant_id": str(tenant_id), "allowed_cidrs": values, "count": len(values)}


@router.post("/tenants/{tenant_id}/ip-allowlist")
async def set_ip_allowlist(tenant_id: UUID, payload: IPAllowlistUpdate, request: Request) -> dict[str, Any]:
    _owner(request, tenant_id)
    if len(payload.cidrs) > 20:
        raise HTTPException(422, "At most 20 CIDRs are allowed")
    try:
        values = list(dict.fromkeys(str(ipaddress.ip_network(value, strict=False)) for value in payload.cidrs))
    except ValueError:
        raise HTTPException(422, "Invalid CIDR") from None
    async with _store(request).sessions.begin() as session:
        await session.execute(update(billing_accounts).where(
            billing_accounts.c.tenant_id == str(tenant_id)).values(allowed_cidrs=values))
    return {"tenant_id": str(tenant_id), "allowed_cidrs": values, "count": len(values)}


@router.post("/tenants/{tenant_id}/keys", status_code=201)
async def create_key(tenant_id: UUID, payload: KeyCreate, request: Request) -> dict[str, str]:
    _owner(request, tenant_id)
    if payload.role not in {"owner", "scorer", "verifier"}:
        raise HTTPException(422, "Invalid role")
    pepper = request.app.state.settings.key_pepper
    token = secrets.token_urlsafe(32)
    key_id = await issue_common_key(_store(request), str(tenant_id), hash_key(token, pepper), payload.role)
    return {"key_id": key_id, "api_key": token}


@router.delete("/tenants/{tenant_id}/keys/{key_id}", status_code=204)
async def revoke_key(tenant_id: UUID, key_id: UUID, request: Request) -> None:
    _owner(request, tenant_id)
    if not await revoke_common_key(_store(request), str(tenant_id), str(key_id)):
        raise HTTPException(404, "Key not found")


@router.get("/tenants/{tenant_id}/usage")
async def usage(tenant_id: UUID, request: Request) -> dict[str, Any]:
    _owner(request, tenant_id)
    now = datetime.now(timezone.utc)
    month = now.date().replace(day=1)
    async with _store(request).sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        plan = await current_plan(session, str(tenant_id), now)
        row = (await session.execute(select(monthly_usage).where(
            monthly_usage.c.tenant_id == str(tenant_id), monthly_usage.c.month == month))).mappings().first()
        count = await _store(request).active_space_count(session, str(tenant_id))
    policy = tier(plan)
    return {"month": month.isoformat(), "plan": plan, "decisions_used": row["scored"] if row else 0,
            "verified": row["verified"] if row else 0, "decision_limit": policy.decision_limit,
            "spaces_used": count, "max_spaces": policy.max_spaces,
            "resets_at": datetime.combine(next_month(now.date()), datetime.min.time(), tzinfo=timezone.utc).isoformat()}


@router.post("/tenants/{tenant_id}/plan")
async def change_plan(tenant_id: UUID, payload: PlanChange, request: Request) -> dict[str, str]:
    _owner(request, tenant_id)
    if payload.plan not in {"free", "pro", "scale"}:
        raise HTTPException(422, "Invalid self-service plan")
    now = datetime.now(timezone.utc)
    effective = datetime.combine(next_month(now.date()), datetime.min.time(), tzinfo=timezone.utc)
    store = _store(request)
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
                                         .with_for_update())).mappings().one()
        if payload.plan in {"pro", "scale"} and account["paddle_subscription_id"]:
            raise HTTPException(409, "Change the subscription price through the billing portal; signed confirmation is required")
        status = "pending_checkout" if payload.plan in {"pro", "scale"} else account["account_status"]
        when = None if status == "pending_checkout" else effective
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
            .values(pending_plan=payload.plan, effective_at=when, account_status=status))
        from jm_hosted.safety.audit import append
        await append(session, str(tenant_id), "TIER_CHANGE")
    return {"pending_plan": payload.plan, "effective_at": when.isoformat() if when else "after_signed_activation"}


def _gateway(request: Request) -> PaddleGateway:
    try:
        return cast(PaddleGateway, getattr(request.app.state, "paddle_gateway", None) or PaddleGateway())
    except ValueError:
        raise HTTPException(503, "Paddle billing disabled") from None


@router.post("/tenants/{tenant_id}/checkout")
async def checkout(tenant_id: UUID, request: Request) -> dict[str, str]:
    _owner(request, tenant_id)
    store = _store(request)
    async with store.sessions() as session:
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id)))).mappings().one()
        tenant = (await session.execute(select(tenants).where(tenants.c.id == str(tenant_id)))).mappings().one()
    if account["pending_plan"] not in {"pro", "scale"} or account["account_status"] != "pending_checkout":
        raise HTTPException(409, "No approved paid checkout")
    gateway = _gateway(request)
    plan = str(account["pending_plan"])
    try:
        base_price = paddle_price_id(plan)
    except ValueError as exc:
        raise HTTPException(503, "Paddle price unavailable") from exc
    customer_id = tenant["paddle_customer_id"] or await gateway.create_customer(tenant["email"])
    if tenant["paddle_customer_id"] is None:
        async with store.sessions.begin() as session:
            await session.execute(update(tenants).where(tenants.c.id == str(tenant_id)).values(paddle_customer_id=customer_id))
    try:
        transaction_id, url = await gateway.create_checkout(customer_id, str(tenant_id), plan)
    except PaddleApiError as exc:
        details = paddle_error_details(exc)
        _log.error("Paddle checkout failed: %s", details)
        raise HTTPException(502, {"error": "paddle_checkout_failed", **details}) from exc
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        current = (await session.execute(select(billing_accounts.c.pending_plan).where(
            billing_accounts.c.tenant_id == str(tenant_id)))).scalar_one()
        if current != account["pending_plan"]:
            raise HTTPException(409, "Paid checkout no longer approved")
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

