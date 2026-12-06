"""Flat subscription usage policy; score counts never create charges."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import billing_accounts, monthly_usage


class ScoreLimitExceeded(Exception):
    def __init__(self, tenant_id: str, plan: str, limit: int) -> None:
        self.body = {"error": "decision_limit_reached", "plan": plan,
                     "limit": limit, "upgrade_url": f"/v1/tenants/{tenant_id}/upgrade"}
        super().__init__("Monthly decision limit exceeded")


async def current_plan(session: AsyncSession, tenant_id: str, now: datetime) -> str:
    """Resolve inherited and scheduled plans under the caller's tenant fence."""
    month = now.date().replace(day=1)
    plan = (await session.execute(select(monthly_usage.c.plan).where(
        monthly_usage.c.tenant_id == tenant_id, monthly_usage.c.month <= month)
        .order_by(monthly_usage.c.month.desc()).limit(1))).scalar_one_or_none() or "free"
    account = (await session.execute(select(billing_accounts).where(
        billing_accounts.c.tenant_id == tenant_id))).mappings().first()
    if account is not None and account["pending_plan"] and account["effective_at"] is not None:
        effective = account["effective_at"]
        if effective.tzinfo is None:
            effective = effective.replace(tzinfo=timezone.utc)
        if effective <= now and account["account_status"] != "pending_checkout":
            plan = account["pending_plan"]
    return str(plan)


async def at_limit(session: AsyncSession, tenant_id: str, plan: str,
                   *, now: datetime | None = None) -> bool:
    """Check the UTC month's score capacity under the caller's tenant fence."""
    from jm_hosted.billing.tiers import tier
    month = (now or datetime.now(timezone.utc)).date().replace(day=1)
    used = (await session.execute(select(monthly_usage.c.scored).where(
        monthly_usage.c.tenant_id == tenant_id, monthly_usage.c.month == month))).scalar_one_or_none()
    return int(used or 0) >= tier(plan).decision_limit
