"""Tenant monthly decision usage for flat subscription limits."""
from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id
from jm_hosted.billing.metering import usage_snapshot
from jm_hosted.billing.tiers import tier
from jm_hosted.models import Usage

router = APIRouter()

@router.get("/usage", response_model=Usage)
async def usage(request: Request, tenant: str = Depends(tenant_id)) -> Usage:
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    month = now.date().replace(day=1)
    store = request.app.state.store
    if store is None:
        count = request.app.state.usage_counts.get(tenant, 0)
        return Usage(tenant_id=tenant, month=month, plan="free", scored=count, verified=0,
                     quota=10_000, accrued_usd="0.00000000")
    async with store.sessions() as session:
        snapshot = await usage_snapshot(session, tenant, now)
    return Usage(tenant_id=tenant, month=month, plan=snapshot.plan, scored=snapshot.scored,
                 verified=snapshot.verified, quota=tier(snapshot.plan).decision_limit,
                 accrued_usd="0.00000000")
