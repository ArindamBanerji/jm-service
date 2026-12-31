"""Tenant monthly allowance and optional activity for the settings view."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import cast

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id
from jm_hosted.billing.metering import usage_snapshot
from jm_hosted.billing.feature_gate import canonical, gate
from jm_hosted.billing.tiers import tier, next_month
from jm_hosted.db.models import decisions, monthly_usage, spaces
from jm_hosted.models import DailyDecisions, PlanName, Usage

router = APIRouter()


@router.get("/usage", response_model=Usage, response_model_exclude_unset=True)
async def usage(request: Request, tenant: str = Depends(tenant_id), details: bool = False) -> Usage:
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    month = now.date().replace(day=1)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=29)
    counts: Counter[str] = Counter()
    store = request.app.state.store
    if store is None:
        plan = getattr(request.state, "plan", "free")
        scored = request.app.state.monthly_scores.get((tenant, month), 0)
        verified = sum(1 for (rid, _), observation in request.app.state.observations.items()
                       if (d := request.app.state.decisions.get(rid)) and d.tenant == tenant
                       and month <= observation["at"].date() <= now.date()
                       and observation["response"].verdict != "NO_LABEL")
        active = {sid for owner, sid in request.app.state.spaces if owner == tenant}
        space_count = len(active)
        entity_count = len({(d.space_id, d.entity_memory_id) for d in request.app.state.decisions.values()
                            if d.tenant == tenant and d.space_id in active and d.entity_memory_id is not None})
        scans = request.app.state.monthly_scans.get((tenant, month), 0)
        if details:
            counts.update(d.scored_at.date().isoformat() for d in request.app.state.decisions.values()
                          if d.tenant == tenant and start <= d.scored_at <= now)
    else:
        async with store.sessions() as session:
            snapshot = await usage_snapshot(session, tenant, now, include_spaces=True)
            plan, scored, verified = snapshot.plan, snapshot.scored, snapshot.verified
            space_count = snapshot.active_spaces
            entity_ids = select(decisions.c.space_id, decisions.c.entity_memory_id).join(
                spaces, spaces.c.id == decisions.c.space_id).where(decisions.c.tenant_id == tenant,
                spaces.c.deleted_at.is_(None), decisions.c.entity_memory_id.is_not(None)).distinct().subquery()
            entity_count = await session.scalar(select(func.count()).select_from(entity_ids)) or 0
            scans = await session.scalar(select(monthly_usage.c.scans).filter_by(tenant_id=tenant, month=month)) or 0
            if details:
                stamp = decisions.c.scored_at
                day = func.date(func.timezone("UTC", stamp) if session.get_bind().dialect.name == "postgresql" else stamp)
                rows = await session.execute(select(day, func.count()).where(
                    decisions.c.tenant_id == tenant, stamp >= start, stamp <= now).group_by(day))
                counts.update({str(key): count for key, count in rows})
    entitlement = tier(plan, tenant)
    end = next_month(month)
    limit = entitlement.decision_limit
    result = Usage(tenant_id=tenant, month=month, plan=cast(PlanName, plan), tier=canonical(plan), scored=scored,
                   verified=verified, quota=limit, accrued_usd="0.00000000", decisions_this_month=scored,
                   decisions_limit=limit, spaces_used=space_count, spaces_limit=entitlement.max_spaces,
                   entities_used=entity_count, entities_limit=gate.entity_limit(plan),
                   scans_this_month=scans, scans_limit=entitlement.scans_limit, billing_period_start=month,
                   billing_period_end=end, days_remaining=(end - now.date()).days,
                   usage_pct=scored / limit if limit else 0.0)
    if details:
        if store is not None:
            result.key_id = str(request.state.key_id)
        result.key_role = "owner" if store is None else request.state.key_role
        result.space_limit = entitlement.max_spaces
        days = [start.date() + timedelta(days=i) for i in range(30)]
        result.daily = [DailyDecisions(day=d, count=counts[d.isoformat()]) for d in days]
    return result
