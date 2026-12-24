"""Operator tenant provisioning and owner key management."""
# mypy: disable-error-code=type-arg
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from jm_hosted._typing import Request
from jm_hosted.middleware.body import BodyReader
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from paddle_billing.Exceptions.ApiError import ApiError as PaddleApiError
from sqlalchemy.exc import IntegrityError
from sqlalchemy import delete, func, insert, literal, select, tuple_, update
from dakshineshwari_common.auth import hash_key
from dakshineshwari_common.tenant import (create_tenant as provision_common,
                                           create_key as issue_common_key,
                                           revoke_key as revoke_common_key)
from jm_hosted.db.models import billing_accounts, checkout_intents, log_entries, tenants
from jm_hosted.billing.paddle import PaddleGateway, _record_plan, paddle_error_details
from jm_hosted.billing.tiers import next_month, paddle_price_id, tier

from jm_hosted.billing.metering import current_plan, usage_snapshot
from jm_hosted.models import TenantCreate
from jm_hosted.storage.postgres import PostgresStore

router = APIRouter()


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


def _operator(request: Request, denial: int = 403) -> None:
    expected = request.app.state.settings.operator_token
    given = request.headers.get("authorization", "")
    if not expected or not hmac.compare_digest(given.encode("utf-8"), f"Bearer {expected}".encode("utf-8")):
        raise HTTPException(denial, "Operator credential required")


class DrainAttrs(BaseModel):
    service: str | None = Field(default=None, max_length=256)
    deployment_id: str | None = Field(default=None, max_length=256)


class DrainLog(BaseModel):
    timestamp: str = Field(max_length=128)
    message: str = Field(max_length=16_384)
    severity: str = Field(max_length=32)
    attrs: DrainAttrs


DRAIN_MAX_BYTES = 1024 * 1024
DRAIN_MAX_ROWS = 500
_drain_batch: TypeAdapter[list[DrainLog]] = TypeAdapter(list[DrainLog])


@router.post("/admin/log-drain")
async def receive_log_drain(request: Request) -> dict[str, str]:
    expected = os.environ.get("JM_LOG_DRAIN_TOKEN")
    if expected and not hmac.compare_digest(request.headers.get("x-jm-drain-token", "").encode(), expected.encode()):
        raise HTTPException(403, "Drain credential required")
    body = await BodyReader.read(request, limit=DRAIN_MAX_BYTES, detail="Log drain byte limit exceeded")
    try:
        items = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(422, "Invalid log drain batch") from None
    if not isinstance(items, list):
        raise HTTPException(422, "Expected a log array")
    if len(items) > DRAIN_MAX_ROWS:
        raise HTTPException(413, "Log drain row limit exceeded")
    try:
        batch = _drain_batch.validate_python(items)
    except ValidationError:
        raise HTTPException(422, "Invalid log drain batch") from None
    rows = [{"severity": entry.severity, "message": entry.message,
             "service": entry.attrs.service, "deployment_id": entry.attrs.deployment_id,
             "raw": {"timestamp": entry.timestamp}} for entry in batch]
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)  # TIMING-SAFE: server-owned UTC timestamp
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
                    search: str | None = Query(None, max_length=256),
                    before_id: int | None = Query(None, gt=0)) -> list[dict[str, Any]]:
    _operator(request)
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    try:
        until = until or now
        until = until.replace(tzinfo=timezone.utc) if until.tzinfo is None else until.astimezone(timezone.utc)
        if since is None:
            earliest = datetime.min.replace(tzinfo=timezone.utc)
            since = max(until, earliest + timedelta(days=1)) - timedelta(days=1)
        since = since.replace(tzinfo=timezone.utc) if since.tzinfo is None else since.astimezone(timezone.utc)
    except OverflowError:
        raise HTTPException(422, "Invalid log query time") from None
    if since > until or until - since > timedelta(days=7):
        raise HTTPException(422, "Log query range must be at most seven days")
    # A scalar JSON projection also bounds responses for legacy rows with large raw payloads.
    query = select(log_entries.c.id, log_entries.c.received_at, log_entries.c.severity,
                   func.substr(log_entries.c.message, 1, 4096).label("message"),
                   log_entries.c.service, log_entries.c.deployment_id,
                   func.substr(log_entries.c.raw["timestamp"].as_string(), 1, 128).label("timestamp"))
    if severity is not None:
        query = query.where(log_entries.c.severity == severity)
    query = query.where(log_entries.c.received_at.between(since, until))
    if service is not None:
        query = query.where(log_entries.c.service == service)
    if search is not None:
        query = query.where(log_entries.c.message.icontains(search, autoescape=True))
    if before_id is not None:
        anchor = select(log_entries.c.received_at).where(log_entries.c.id == before_id).correlate(None).scalar_subquery()
        query = query.where(tuple_(log_entries.c.received_at, log_entries.c.id) < tuple_(anchor, literal(before_id)))
    query = query.order_by(log_entries.c.received_at.desc(), log_entries.c.id.desc()).limit(limit)
    async with _store(request).sessions() as session:
        rows = (await session.execute(query)).mappings().all()
    return [{**{key: value for key, value in row.items() if key != "timestamp"},
             "raw": {"timestamp": row["timestamp"]} if row["timestamp"] else {}} for row in rows]


async def provision_owner(request: Request, email: str, zdr: bool, *, key_prefix: str = "") -> tuple[str, str]:
    """Create a tenant and its first owner key in one store transaction."""
    pepper = request.app.state.settings.key_pepper
    token = key_prefix + secrets.token_urlsafe(32)
    tenant_id = await provision_common(_store(request), email, zdr, hash_key(token, pepper))
    return tenant_id, token


async def create_tenant(payload: TenantCreate, request: Request) -> dict[str, str | bool]:
    _operator(request, 401)
    try:
        tenant_id, token = await provision_owner(request, payload.email, payload.zdr)
    except IntegrityError:
        raise HTTPException(409, "Tenant already exists") from None
    return {"tenant_id": tenant_id, "zdr": payload.zdr, "owner_key": token}


@router.post("/admin/set-tier")
async def set_tier(payload: TierOverride, request: Request) -> dict[str, str]:
    _operator(request, 401)
    if payload.plan not in {"free", "starter", "pro", "business", "enterprise"}:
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
        previous_plan = await current_plan(session, tenant_id, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                              .values(account_status="active", pending_plan=None, effective_at=None, paddle_cancel_at=None,
                                      paddle_schedule_seen_at=datetime.now(timezone.utc)))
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
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    month = now.date().replace(day=1)
    async with _store(request).sessions() as session:
        snapshot = await usage_snapshot(session, str(tenant_id), now, include_spaces=True)
    policy = tier(snapshot.plan, str(tenant_id))
    return {"month": month.isoformat(), "plan": snapshot.plan, "decisions_used": snapshot.scored,
            "verified": snapshot.verified, "decision_limit": policy.decision_limit,
            "spaces_used": snapshot.active_spaces, "max_spaces": policy.max_spaces,
            "resets_at": datetime.combine(next_month(now.date()), datetime.min.time(), tzinfo=timezone.utc).isoformat()}


@router.get("/tenants/{tenant_id}/upgrade")
async def upgrade_options(tenant_id: UUID, request: Request) -> dict[str, Any]:
    _owner(request, tenant_id)
    return {"plans": {name: {"decision_limit": tier(name).decision_limit,
                             "max_spaces": tier(name).max_spaces} for name in ("free", "starter", "pro", "business", "enterprise")},
            "plan_url": request.url.path.rsplit("/", 1)[0] + "/plan"}


@router.post("/tenants/{tenant_id}/plan")
async def change_plan(tenant_id: UUID, payload: PlanChange, request: Request) -> dict[str, str]:
    return await _change_plan(tenant_id, payload, request)


async def _change_plan(tenant_id: UUID, payload: PlanChange, request: Request,
                       expected_subscription: str | None = None) -> dict[str, str]:
    _owner(request, tenant_id)
    if payload.plan not in {"free", "starter", "pro", "business"}:
        raise HTTPException(422, "Invalid self-service plan")
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    effective = datetime.combine(next_month(now.date()), datetime.min.time(), tzinfo=timezone.utc)
    store = _store(request)
    async with store.space_write() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        account = (await session.execute(select(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
                                         .with_for_update())).mappings().one()
        if expected_subscription and account["paddle_subscription_id"] != expected_subscription:
            raise HTTPException(409, "Subscription changed. Refresh billing.")
        if payload.plan in {"starter", "pro", "business"} and account["paddle_subscription_id"]:
            raise HTTPException(409, "Change the subscription price through the billing portal; signed confirmation is required")
        pending_checkout = account["account_status"] == "pending_checkout"
        if pending_checkout and account["pending_plan"] == payload.plan:
            return {"pending_plan": payload.plan, "effective_at": "after_signed_activation"}
        if (payload.plan == "free" and account["pending_plan"] == "free"
                and account["paddle_subscription_id"]):
            if account["paddle_cancel_at"] is not None:
                return {"pending_plan": "free", "effective_at": account["paddle_cancel_at"].isoformat()}
            if account["effective_at"] is None and expected_subscription is None:
                return {"pending_plan": "free", "effective_at": "after_signed_cancellation"}
        transaction_id = account["checkout_transaction_id"]
        subscription_id = account["paddle_subscription_id"]
        if account["checkout_operation_id"] and not transaction_id:
            raise HTTPException(409, "Checkout awaiting provider reconciliation")
        if transaction_id:
            # Stop issuing this URL while the provider retires the payable transaction.
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
                                  .values(checkout_url=None))
        previous = account["checkout_operation_id"]
    if transaction_id:
        try:
            await _gateway(request).cancel_checkout(transaction_id)
        except (PaddleApiError, OSError):
            raise HTTPException(502, "Provider checkout cancellation awaiting confirmation") from None
    confirmed_until = None
    if payload.plan == "free" and subscription_id:
        try:
            confirmed_until = await _gateway(request).cancel_subscription(subscription_id)
        except (PaddleApiError, OSError, ValueError):
            raise HTTPException(502, "Provider subscription cancellation awaiting confirmation") from None
    async with store.space_write() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        current = (await session.execute(select(billing_accounts).where(
            billing_accounts.c.tenant_id == str(tenant_id)).with_for_update())).mappings().one()
        if (payload.plan == "free" and subscription_id and current["pending_plan"] == "free"
                and current["paddle_cancel_at"] is not None and current["paddle_subscription_id"] == subscription_id):
            return {"pending_plan": "free", "effective_at": current["paddle_cancel_at"].isoformat()}
        if (current["checkout_operation_id"] != previous or current["paddle_subscription_id"] != subscription_id
                or current["account_status"] != account["account_status"]
                or current["pending_plan"] != account["pending_plan"]
                or current["paddle_schedule_seen_at"] != account["paddle_schedule_seen_at"]):
            raise HTTPException(409, "Billing state changed during plan request")
        when = confirmed_until
        pending: str | None = payload.plan
        if payload.plan in {"starter", "pro", "business"}:
            status, timing = "pending_checkout", "after_signed_activation"
        elif subscription_id:
            status = current["account_status"]
            timing = confirmed_until.isoformat() if confirmed_until else "after_signed_cancellation"
        elif pending_checkout:
            pending, status, timing = None, "active", now.isoformat()
        else:
            when, status, timing = effective, current["account_status"], effective.isoformat()
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
            .values(pending_plan=pending, effective_at=when, paddle_cancel_at=confirmed_until, account_status=status,
                    paddle_schedule_seen_at=now,
                    checkout_operation_id=None, checkout_transaction_id=None, checkout_url=None))
        from jm_hosted.safety.audit import append
        await append(session, str(tenant_id), "TIER_CHANGE")
    return {"pending_plan": payload.plan, "effective_at": timing}


def _gateway(request: Request) -> PaddleGateway:
    try:
        return cast(PaddleGateway, getattr(request.app.state, "paddle_gateway", None) or PaddleGateway())
    except ValueError:
        raise HTTPException(503, "Paddle billing disabled") from None


@router.post("/tenants/{tenant_id}/checkout")
async def checkout(tenant_id: UUID, request: Request) -> dict[str, str]:
    return await issue_checkout(tenant_id, request)


async def issue_checkout(tenant_id: UUID, request: Request, *, expected_plan: str | None = None) -> dict[str, str]:
    _owner(request, tenant_id)
    store = _store(request)
    operation_id = str(uuid4())
    async with store.space_write() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == str(tenant_id)).with_for_update())
        row = (await session.execute(select(billing_accounts, tenants.c.email, tenants.c.paddle_customer_id)
            .select_from(tenants.join(billing_accounts, billing_accounts.c.tenant_id == tenants.c.id))
            .where(tenants.c.id == str(tenant_id)).with_for_update())).mappings().one()
        if expected_plan and row["pending_plan"] != expected_plan:
            raise HTTPException(409, "Plan changed during checkout")
        if row["pending_plan"] not in {"starter", "pro", "business"} or row["account_status"] != "pending_checkout":
            raise HTTPException(409, "No approved paid checkout")
        if row["checkout_transaction_id"] and row["checkout_url"]:
            return {"transaction_id": row["checkout_transaction_id"], "checkout_url": row["checkout_url"]}
        if row["checkout_operation_id"] or row["checkout_transaction_id"]:
            raise HTTPException(409, "Checkout awaiting provider reconciliation")
        gateway = _gateway(request)
        plan = row["pending_plan"]
        try:
            base_price = paddle_price_id(plan)
        except ValueError:
            raise HTTPException(503, "Paddle price unavailable") from None
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
                              .values(checkout_operation_id=operation_id))
    try:
        customer_id = row["paddle_customer_id"]
        if customer_id is None:
            customer_id = await gateway.create_customer(row["email"])
            async with store.sessions.begin() as session:
                await session.execute(update(tenants).where(tenants.c.id == str(tenant_id))
                                      .values(paddle_customer_id=customer_id))
        transaction_id, url = await gateway.create_checkout(customer_id, str(tenant_id), plan, operation_id)
    except PaddleApiError as exc:
        # A definitive validation rejection is safe to retry. Leave ambiguous failures reserved.
        if exc.response.status_code in {400, 422}:
            async with store.sessions.begin() as session:
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id),
                    billing_accounts.c.checkout_operation_id == operation_id,
                    billing_accounts.c.checkout_transaction_id.is_(None)).values(checkout_operation_id=None))
        raise HTTPException(502, {"error": "paddle_checkout_failed", **paddle_error_details(exc)}) from None
    except (OSError, ValueError):
        raise HTTPException(502, "Checkout awaiting provider reconciliation") from None
    async with store.space_write() as session:
        current = (await session.execute(select(billing_accounts).where(
            billing_accounts.c.tenant_id == str(tenant_id)).with_for_update())).mappings().one()
        if current["checkout_operation_id"] != operation_id:
            raise HTTPException(409, "Paid checkout no longer approved")
        approved = current["pending_plan"] == plan and current["account_status"] == "pending_checkout"
        if current["checkout_transaction_id"] is None:
            await session.execute(insert(checkout_intents).values(transaction_id=transaction_id,
                tenant_id=str(tenant_id), customer_id=customer_id, price_id=base_price,
                created_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
        elif current["checkout_transaction_id"] != transaction_id:
            raise HTTPException(409, "Checkout awaiting provider reconciliation")
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == str(tenant_id))
                              .values(checkout_transaction_id=transaction_id, checkout_url=url if approved else None))
    if not approved:
        raise HTTPException(409, "Paid checkout no longer approved")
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

