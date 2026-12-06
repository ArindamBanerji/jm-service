"""Tenant monthly decision usage for flat subscription limits."""
from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Request
from jm_hosted.auth import tenant_id
from jm_hosted.billing.metering import current_plan
from jm_hosted.billing.tiers import tier
from jm_hosted.models import Usage

router = APIRouter()

@router.get("/usage", response_model=Usage)
async def usage(request: Request, tenant: str = Depends(tenant_id)) -> Usage:  # type: ignore[type-arg]
    now = datetime.now(timezone.utc)
    month = now.date().replace(day=1)
    store = request.app.state.store
    if store is None:
        count = request.app.state.usage_counts.get(tenant, 0)
        return Usage(tenant_id=tenant, month=month, plan="free", scored=count, verified=0,
                     quota=10_000, accrued_usd="0.00000000")
    row = await store.usage(tenant, month)
    if row is not None:
        plan = row["plan"]
    else:
        async with store.sessions() as session:
            plan = await current_plan(session, tenant, now)
    return Usage(tenant_id=tenant, month=month, plan=plan, scored=row["scored"] if row else 0,
                 verified=row["verified"] if row else 0, quota=tier(plan).decision_limit,
                 accrued_usd="0.00000000")
