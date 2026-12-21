"""Tenant monthly allowance and optional activity for the settings view."""
from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id
from jm_hosted.billing.metering import usage_snapshot
from jm_hosted.billing.tiers import tier
from jm_hosted.db.models import decisions
from jm_hosted.models import DailyDecisions, Usage

router = APIRouter()


@router.get("/usage", response_model=Usage, response_model_exclude_unset=True)
async def usage(request: Request, tenant: str = Depends(tenant_id), details: bool = False) -> Usage:
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    month = now.date().replace(day=1)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=29)
    counts: Counter[str] = Counter()
    store = request.app.state.store
    if store is None:
        result = Usage(tenant_id=tenant, month=month, plan="free", scored=request.app.state.usage_counts.get(tenant, 0),
                       verified=0, quota=tier("free").decision_limit, accrued_usd="0.00000000")
        if details:
            counts.update(d.scored_at.date().isoformat() for d in request.app.state.decisions.values()
                          if d.tenant == tenant and start <= d.scored_at <= now)
    else:
        async with store.sessions() as session:
            snapshot = await usage_snapshot(session, tenant, now)
            result = Usage(tenant_id=tenant, month=month, plan=snapshot.plan, scored=snapshot.scored,
                           verified=snapshot.verified, quota=tier(snapshot.plan).decision_limit, accrued_usd="0.00000000")
            if details:
                stamp = decisions.c.scored_at
                day = func.date(func.timezone("UTC", stamp) if session.get_bind().dialect.name == "postgresql" else stamp)
                rows = await session.execute(select(day, func.count()).where(
                    decisions.c.tenant_id == tenant, stamp >= start, stamp <= now).group_by(day))
                counts.update({str(key): count for key, count in rows})
    if details:
        result.key_role = "owner" if store is None else request.state.key_role
        result.space_limit = tier(result.plan).max_spaces
        days = [start.date() + timedelta(days=i) for i in range(30)]
        result.daily = [DailyDecisions(day=d, count=counts[d.isoformat()]) for d in days]
    return result
