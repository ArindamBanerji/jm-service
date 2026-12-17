"""Tenant-scoped conservation status endpoint."""
from __future__ import annotations

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request

from jm_hosted.scoring.transfer import memory_gate_decisions
from jm_hosted.auth import tenant_id
from jm_hosted.models import GateView
from jm_hosted.scoring.gate import category_gate
from jm_hosted.storage import flows

router = APIRouter()


@router.get("/spaces/{space_id}/gate", response_model=GateView)
async def get_gate(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> GateView:
    if request.app.state.store is not None:
        return await flows.gate(request.app.state.store, tenant, space_id, request)
    with request.app.state.write_lock:
        space = request.app.state.spaces.get((tenant, space_id))
        if space is None:
            raise HTTPException(404, "Space not found")
        scoped = memory_gate_decisions(request.app.state, tenant, space_id)
        sources = {receipt: saved["response"].evidence_source
                   for (receipt, _), saved in request.app.state.observations.items()
                   if saved["response"].verdict != "NO_LABEL"}
        result = GateView(revision=space.revision,
                          categories=[category_gate(c, scoped, request.app.state.finals, sources,
                                                    forced_closed=(tenant, space_id, c) in request.app.state.regime_closed or
                                                    not request.app.state.qualification_engine.gate_allowed(tenant, space_id),
                                                    empty_basis="attested" if space.evidence_policy == "attested_only"
                                                    else "reported") for c in space.config.categories])
    return result
