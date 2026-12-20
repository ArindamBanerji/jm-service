"""Flat subscription usage policy; score counts never create charges."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, cast

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import billing_accounts, monthly_usage, spaces, tenants

from jm_hosted.models import PlanName


class ScoreLimitExceeded(Exception):
    def __init__(self, tenant_id: str, plan: str, limit: int) -> None:
        self.body = {"error": "decision_limit_reached", "plan": plan,
                     "limit": limit, "upgrade_url": f"/v1/tenants/{tenant_id}/upgrade"}
        super().__init__("Monthly decision limit exceeded")


@dataclass(frozen=True)
class UsageSnapshot:
    plan: PlanName
    account_status: str
    scored: int
    verified: int
    allowed_cidrs: tuple[str, ...]
    active_spaces: int
    zdr: bool = False


async def usage_snapshot(session: AsyncSession, tenant_id: str, now: datetime,
                         *, include_spaces: bool = False) -> UsageSnapshot:
    """Read policy and period counters from the same database snapshot."""
    month = now.date().replace(day=1)
    history = monthly_usage.alias("history")
    inherited = select(history.c.plan).where(
        history.c.tenant_id == tenant_id, history.c.month <= month
    ).order_by(history.c.month.desc()).limit(1).scalar_subquery()
    effective = and_(billing_accounts.c.pending_plan.is_not(None),
                     billing_accounts.c.effective_at <= now,
                     or_(billing_accounts.c.paddle_subscription_id.is_(None),
                         billing_accounts.c.pending_plan != "free"),
                     billing_accounts.c.account_status != "pending_checkout")
    plan = case((effective, billing_accounts.c.pending_plan), else_=func.coalesce(inherited, "free"))
    query = select(plan.label("plan"), tenants.c.zdr, billing_accounts.c.account_status,
                   billing_accounts.c.allowed_cidrs, monthly_usage.c.scored,
                   monthly_usage.c.verified).select_from(
        tenants.outerjoin(billing_accounts, billing_accounts.c.tenant_id == tenants.c.id)
        .outerjoin(monthly_usage, and_(monthly_usage.c.tenant_id == tenants.c.id,
                                       monthly_usage.c.month == month))
    ).where(tenants.c.id == tenant_id)
    if include_spaces:
        active = select(func.count()).select_from(spaces).where(
            spaces.c.tenant_id == tenant_id, spaces.c.deleted_at.is_(None)).scalar_subquery()
        query = query.add_columns(active.label("active_spaces"))
    row = (await session.execute(query)).mappings().one_or_none()
    if row is None:
        return UsageSnapshot("free", "active", 0, 0, (), 0)
    return UsageSnapshot(cast(PlanName, row["plan"]), row["account_status"] or "active", row["scored"] or 0,
                         row["verified"] or 0, tuple(row["allowed_cidrs"] or ()), row.get("active_spaces", 0), bool(row["zdr"]))


async def current_plan(session: AsyncSession, tenant_id: str, now: datetime) -> str:
    return (await usage_snapshot(session, tenant_id, now)).plan


async def initialize_month(session: AsyncSession, tenant_id: str, now: datetime, *,
                           plan: str | None = None, scored: int = 0, verified: int = 0) -> str:
    """Apply the receipt's counter change and effective plan in one fenced write."""
    from jm_hosted.billing.tiers import tier
    if plan is None:
        plan = await current_plan(session, tenant_id, now)
    limit = tier(plan).decision_limit
    statement: Any = (pg_insert(monthly_usage) if session.get_bind().dialect.name == "postgresql"
                      else sqlite_insert(monthly_usage))
    statement = statement.values(tenant_id=tenant_id, month=now.date().replace(day=1), plan=plan,
                                 unit_usd=0, scored=scored, verified=verified)
    changed = await session.scalar(statement.on_conflict_do_update(
        index_elements=["tenant_id", "month"], set_={
            "plan": plan, "unit_usd": 0, "scored": monthly_usage.c.scored + scored,
            "verified": monthly_usage.c.verified + verified
        }, where=(monthly_usage.c.scored < limit) if scored else None
    ).returning(monthly_usage.c.tenant_id))
    if changed is None:
        raise ScoreLimitExceeded(tenant_id, plan, limit)
    return plan


async def at_limit(session: AsyncSession, tenant_id: str, plan: str,
                   *, now: datetime | None = None) -> bool:
    """Check the UTC month's score capacity under the caller's tenant fence."""
    from jm_hosted.billing.tiers import tier
    month = (now or datetime.now(timezone.utc)).date().replace(day=1)  # TIMING-SAFE: server-owned UTC timestamp
    used = (await session.execute(select(monthly_usage.c.scored).where(
        monthly_usage.c.tenant_id == tenant_id, monthly_usage.c.month == month))).scalar_one_or_none()
    return int(used or 0) >= tier(plan).decision_limit
