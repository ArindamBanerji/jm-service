"""Lifetime paired JEV analytics."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.tiers import tier
from jm_hosted.db.models import decisions, observations, spaces
from jm_hosted.models import Jev
from jm_hosted.scoring.jev_measure import measure_jev

router = APIRouter()


async def _database_jev(request: Request, tenant: str, space_id: UUID) -> Jev:
    store = request.app.state.store
    async with store.sessions() as session:
        exists = await session.execute(select(spaces.c.id).where(spaces.c.deleted_at.is_(None), spaces.c.tenant_id == tenant,
                                                                 spaces.c.id == str(space_id)))
        if exists.scalar_one_or_none() is None:
            raise HTTPException(404, "Space not found")
        decision_rows = (await session.execute(select(decisions).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id)))).mappings().all()
        observation_rows = (await session.execute(select(observations).join(
            decisions, decisions.c.receipt_id == observations.c.receipt_id).where(
                decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                observations.c.verdict != "NO_LABEL"))).mappings().all()
    return measure_jev(decision_rows, observation_rows)


async def _jev(request: Request, tenant: str, space_id: UUID) -> Jev:
    if request.app.state.store is not None:
        return await _database_jev(request, tenant, space_id)
    if (tenant, space_id) not in request.app.state.spaces:
        raise HTTPException(404, "Space not found")
    decisions_for_space = [d for d in request.app.state.decisions.values()
                           if d.tenant == tenant and d.space_id == space_id]
    receipt_ids = {d.receipt_id for d in decisions_for_space}
    observations_for_space = [v["response"] for (receipt, _), v in request.app.state.observations.items()
                              if receipt in receipt_ids]
    return measure_jev(decisions_for_space, observations_for_space)


@router.get("/spaces/{space_id}/jev", response_model=Jev)
async def get_jev(space_id: UUID, request: Request,
                  tenant: str = Depends(tenant_id)) -> Jev:  # type: ignore[type-arg]
    if request.app.state.store is not None:
        require_role(request, {"owner"})
        usage = await request.app.state.store.usage(tenant, datetime.now(timezone.utc).date().replace(day=1))
        if usage is not None:
            plan = usage["plan"]
        else:
            from jm_hosted.billing.metering import current_plan
            async with request.app.state.store.sessions() as session:
                plan = await current_plan(session, tenant, datetime.now(timezone.utc))
        if plan == "free":
            raise HTTPException(403, "Full analytics requires an eligible plan")
    return await _jev(request, tenant, space_id)


@router.get("/spaces/{space_id}/jev/report", response_model=Jev)
async def get_jev_report(space_id: UUID, request: Request,
                         tenant: str = Depends(tenant_id)) -> Jev:  # type: ignore[type-arg]
    return await _jev(request, tenant, space_id)
