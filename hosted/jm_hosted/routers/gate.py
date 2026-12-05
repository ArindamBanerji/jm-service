"""Tenant-scoped conservation status endpoint."""
from __future__ import annotations

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request

from jm_hosted.auth import tenant_id
from jm_hosted.models import GateView
from jm_hosted.scoring.gate import category_gate
from jm_hosted.storage import flows

router = APIRouter()


@router.get("/spaces/{space_id}/gate", response_model=GateView)
async def get_gate(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> GateView:  # type: ignore[type-arg]
    if request.app.state.store is not None:
        return await flows.gate(request.app.state.store, tenant, space_id)
    with request.app.state.write_lock:
        space = request.app.state.spaces.get((tenant, space_id))
        if space is None:
            raise HTTPException(404, "Space not found")
        scoped = [d for d in request.app.state.decisions.values() if d.tenant == tenant and d.space_id == space_id]
        return GateView(revision=space.revision,
                        categories=[category_gate(c, scoped, request.app.state.finals) for c in space.config.categories])
