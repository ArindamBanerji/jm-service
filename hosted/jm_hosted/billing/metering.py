"""Flat subscription usage policy; score counts never create charges."""
from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from jm_hosted.billing.feature_gate import PRICING
from jm_hosted.billing.tiers import next_month
from datetime import datetime, timezone
from typing import Any, cast

from sqlalchemy import String, cast as sql_cast, and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import billing_accounts, monthly_usage, spaces, tenants

from jm_hosted.models import PlanName


class ScoreLimitExceeded(Exception):
    def __init__(self, tenant_id: str, plan: str, limit: int, now: datetime, used: int | None = None) -> None:
        reset = datetime.combine(next_month(now.date()), datetime.min.time(), tzinfo=timezone.utc)
        self.retry_after = max(1, ceil((reset - now).total_seconds()))
        self.body = {"error": "decision_limit_reached", "plan": plan,
                     "limit": limit, "stage": "quota", "exempt": False, "retry_after": self.retry_after,
                     "upgrade_url": PRICING, "decisions_used": limit if used is None else used,
                     "decisions_limit": limit, "resets_at": reset.strftime("%Y-%m-%dT%H:%M:%SZ")}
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
    credential_agent: str | None = None
    base_plan: str = "free"


async def usage_snapshot(session: AsyncSession, tenant_id: str, now: datetime,
                         *, include_spaces: bool = False, credential_key_id: str | None = None,
                         inherited_plan: str | None = None) -> UsageSnapshot:
    """Read policy and period counters from the same database snapshot."""
    month = now.date().replace(day=1)
    history = monthly_usage.alias("history")
    inherited = select(history.c.plan).where(
        history.c.tenant_id == tenant_id, history.c.month <= month
    ).order_by(history.c.month.desc()).limit(1).scalar_subquery()
    effective = and_(billing_accounts.c.pending_plan.is_not(None),
                     billing_accounts.c.effective_at <= now,
                     or_(billing_accounts.c.paddle_subscription_id.is_(None),
                         billing_accounts.c.pending_plan != "free",
                         billing_accounts.c.paddle_cancel_at == billing_accounts.c.effective_at),
                     billing_accounts.c.account_status != "pending_checkout")
    # Current-month writes and scheduled changes always override cached history.
    base = func.coalesce(monthly_usage.c.plan, inherited_plan if inherited_plan is not None else inherited, "free")
    plan = case((effective, billing_accounts.c.pending_plan), else_=base)
    query = select(plan.label("plan"), base.label("base_plan"), tenants.c.zdr, billing_accounts.c.account_status,
                   billing_accounts.c.allowed_cidrs, monthly_usage.c.scored,
                   monthly_usage.c.verified).select_from(
        tenants.outerjoin(billing_accounts, billing_accounts.c.tenant_id == tenants.c.id)
        .outerjoin(monthly_usage, and_(monthly_usage.c.tenant_id == tenants.c.id,
                                       monthly_usage.c.month == month))
    ).where(tenants.c.id == tenant_id)
    if credential_key_id is not None:
        from jm_hosted.conservation.partitions import credentials

        # Read binding identity and retirement with the mandatory policy snapshot.
        # A worker never grants access based on a stale cached permission.
        agent = select(case((credentials.c.active, sql_cast(credentials.c.agent_id, String)),
                            else_="inactive")).where(credentials.c.tenant_id == tenant_id,
                            credentials.c.key_id == credential_key_id).limit(1).scalar_subquery()
        query = query.add_columns(agent.label("credential_agent"))
    if include_spaces:
        active = select(func.count()).select_from(spaces).where(
            spaces.c.tenant_id == tenant_id, spaces.c.deleted_at.is_(None)).scalar_subquery()
        query = query.add_columns(active.label("active_spaces"))
    row = (await session.execute(query)).mappings().one_or_none()
    if row is None:
        return UsageSnapshot("free", "active", 0, 0, (), 0)
    return UsageSnapshot(cast(PlanName, row["plan"]), row["account_status"] or "active", row["scored"] or 0,
                         row["verified"] or 0, tuple(row["allowed_cidrs"] or ()), row.get("active_spaces", 0), bool(row["zdr"]),
                         row.get("credential_agent"), row["base_plan"])


async def current_plan(session: AsyncSession, tenant_id: str, now: datetime) -> str:
    return (await usage_snapshot(session, tenant_id, now)).plan


async def initialize_month(session: AsyncSession, tenant_id: str, now: datetime, *,
                           plan: str | None = None, scored: int = 0, verified: int = 0,
                           decision_limit_exempt: bool = False) -> str:
    """Apply the receipt's counter change and effective plan in one fenced write."""
    from jm_hosted.billing.tiers import tier
    if plan is None:
        plan = await current_plan(session, tenant_id, now)
    limit = tier(plan, tenant_id).decision_limit
    statement: Any = (pg_insert(monthly_usage) if session.get_bind().dialect.name == "postgresql"
                      else sqlite_insert(monthly_usage))
    statement = statement.values(tenant_id=tenant_id, month=now.date().replace(day=1), plan=plan,
                                 unit_usd=0, scored=scored, verified=verified)
    changed = await session.scalar(statement.on_conflict_do_update(
        index_elements=["tenant_id", "month"], set_={
            "plan": plan, "unit_usd": 0, "scored": monthly_usage.c.scored + scored,
            "verified": monthly_usage.c.verified + verified
        }, where=(monthly_usage.c.scored < limit) if scored and limit is not None and not decision_limit_exempt else None
    ).returning(monthly_usage.c.tenant_id))
    if changed is None:
        assert limit is not None
        used = await session.scalar(select(monthly_usage.c.scored).filter_by(tenant_id=tenant_id, month=now.date().replace(day=1)))
        raise ScoreLimitExceeded(tenant_id, plan, limit, now, used)
    return plan


async def at_limit(session: AsyncSession, tenant_id: str, plan: str,
                   *, now: datetime | None = None) -> bool:
    """Check the UTC month's score capacity under the caller's tenant fence."""
    from jm_hosted.billing.tiers import tier
    month = (now or datetime.now(timezone.utc)).date().replace(day=1)  # TIMING-SAFE: server-owned UTC timestamp
    used = (await session.execute(select(monthly_usage.c.scored).where(
        monthly_usage.c.tenant_id == tenant_id, monthly_usage.c.month == month))).scalar_one_or_none()
    limit = tier(plan, tenant_id).decision_limit
    return limit is not None and int(used or 0) >= limit
