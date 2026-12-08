"""Trial expiry and transactional label-volume enforcement."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import ApiKey, TenantGuard
from db.tenant_lock import lock_tenant
from db.entitlement import EntitlementPurpose, UPGRADE_URL, entitlement_decision, expired_trial_error, require_payer_eligibility, resolve_entitlement

TRIAL_DAYS = 14
DAILY_TRIAL_CAP = 50

TIER_MONTHLY_CAPS: dict[str, int | None] = {
    "trial": None,
    "starter": 10_000,
    "professional": 100_000,
    "business": 1_000_000,
    "scale": None,
    "enterprise": None,
}


def check_trial_expiry(api_key_record: ApiKey) -> None:
    if entitlement_decision(api_key_record).state == "trial_expired":
        raise expired_trial_error()


def check_volume_cap(api_key_record: ApiKey, quantity: int = 1) -> dict[str, str] | None:
    tier = api_key_record.tier or "trial"
    if tier not in TIER_MONTHLY_CAPS:
        raise HTTPException(403, detail="Unknown subscription tier")
    cap = TIER_MONTHLY_CAPS[tier]
    if cap is None:
        return None
    used = api_key_record.labels_this_month or 0
    if used + quantity > cap:
        raise HTTPException(429, detail={
            "error": "volume_exceeded",
            "scope": "monthly",
            "message": f"Monthly volume cap ({cap:,} labels) reached for {tier} tier.",
            "upgrade_url": UPGRADE_URL,
        })
    if used >= int(cap * 0.9):
        return {"X-Volume-Warning": f"{used}/{cap} labels used this month"}
    return None


async def begin_scoring(session: AsyncSession, tenant: str, purpose: EntitlementPurpose) -> ApiKey:
    guards = sorted({tenant, str(session.info["tenant_id"])})
    for guard in guards:
        if await session.get(TenantGuard, guard) is None:
            # Bootstrap old tenants once, before taking the project lock.
            await lock_tenant(session, guard)
    payer = await resolve_entitlement(tenant, session, purpose=purpose)
    session.info["score_fence"] = (tenant, payer.id, payer.state_version, purpose, guards)
    session.info["score_quantity"] = 0
    return payer


async def finish_scoring(session: AsyncSession) -> None:
    tenant, payer_id, generation, purpose, guards = session.info.pop("score_fence")
    quantity = session.info.pop("score_quantity")
    # Lifecycle writers take these guards before project locks. Never wait on
    # an exclusive lifecycle guard while this transaction holds a project.
    try:
        await session.execute(select(TenantGuard.tenant_id).where(
            TenantGuard.tenant_id.in_(guards)).order_by(TenantGuard.tenant_id)
            .with_for_update(read=True, nowait=True))
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) == "55P03":
            raise HTTPException(409, "Account state is changing; retry") from None
        raise
    payer = await resolve_entitlement(tenant, session, for_update=True, quota_lock=True, purpose=purpose)
    if payer.id != payer_id or payer.state_version != generation:
        raise HTTPException(409, "Project payer changed; retry")
    if quantity:
        _reserve(session, payer, entitlement_decision(payer).state, quantity)


async def reserve_label_capacity(session: AsyncSession, locked_payer: ApiKey | None = None) -> dict[str, str] | None:
    """Reserve one scored label in the caller's transaction, locking the API key row."""
    tenant_id = session.info.get("tenant_id")
    if not isinstance(tenant_id, str):
        raise HTTPException(401, detail="Invalid API key")
    if "score_fence" in session.info:
        session.info["score_quantity"] += 1
        return None
    if locked_payer is None:
        record = await resolve_entitlement(tenant_id, session, for_update=True, purpose="write")
        state = entitlement_decision(record).state
    else:
        record = locked_payer
        if record.tenant_id != tenant_id or record.id != session.info.get("payer_key_id"):
            raise HTTPException(403, "Project payer is unavailable")
        state = require_payer_eligibility(
            record, "write" if session.info.get("project_role") == "owner" else "member_write"
        ).state

    return _reserve(session, record, state, 1)


def _reserve(session: AsyncSession, record: ApiKey, state: str, quantity: int) -> dict[str, str] | None:
    now = datetime.now(timezone.utc)
    day_key = now.strftime("%Y-%m-%d")
    month_key = now.strftime("%Y-%m")
    if record.labels_day_key != day_key:
        record.labels_day_key = day_key
        record.labels_today = 0
    if record.labels_month_key != month_key:
        record.labels_month_key = month_key
        record.labels_this_month = 0

    cancellation_effective = state == "cancelled"
    if (record.tier or "trial") == "trial" or cancellation_effective:
        if record.labels_today + quantity > DAILY_TRIAL_CAP:
            raise HTTPException(429, detail={
                "error": "volume_exceeded",
                "scope": "daily",
                "message": f"Daily trial cap ({DAILY_TRIAL_CAP} labels) reached.",
                "upgrade_url": UPGRADE_URL,
            })
    else:
        check_volume_cap(record, quantity)

    record.labels_today += quantity
    record.labels_this_month += quantity
    warning = None
    cap = None if cancellation_effective else TIER_MONTHLY_CAPS[record.tier or "trial"]
    if cap is not None and record.labels_this_month >= int(cap * 0.9):
        warning = {"X-Volume-Warning": f"{record.labels_this_month}/{cap} labels used this month"}
    if warning:
        session.info["volume_warning"] = warning["X-Volume-Warning"]
    return warning
