"""Tenant-scoped Entity Memory inspection and confirmed resets."""
from __future__ import annotations

from uuid import UUID
from dataclasses import asdict
from typing import Literal
from pydantic import BaseModel
from jm_hosted.entity_step_change import EntityStepChangeDetector
from jm_hosted.auth import require_role
from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import tenant_id
from jm_hosted.entity_memory import EntityMemoryStore

router = APIRouter(dependencies=[Depends(gated("entity_memory"))])


def _memory(request: Request) -> EntityMemoryStore:
    return request.app.state.entity_memory


async def _space_exists(request: Request, tenant: str, space_id: UUID) -> None:
    if request.app.state.store is not None:
        if await request.app.state.store.space(tenant, str(space_id)) is None:
            raise HTTPException(404, "Space not found")
    elif (tenant, space_id) not in request.app.state.spaces:
        raise HTTPException(404, "Space not found")


@router.get("/spaces/{space_id}/entities/alerts")
async def alerts(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict[str, object]:
    await _space_exists(request, tenant, space_id)
    results = await EntityStepChangeDetector().scan_all(space_id, _memory(request), limit=None)
    return {"alerts": [asdict(item) for item in results]}


@router.get("/spaces/{space_id}/entity-memory")
async def catalog(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict[str, object]:
    await _space_exists(request, tenant, space_id)
    memory = _memory(request)
    detector = EntityStepChangeDetector()
    rows = await memory.list_entities(space_id, limit=None)
    return {"entities": [{**row.as_dict(), "status": detector.evaluate(row.entity_id, row.qualities).recommendation}
                         for row in rows]}


class ResetConfirmation(BaseModel):
    confirm: Literal[True]


@router.post("/spaces/{space_id}/entities/{entity_id}/reset")
async def reset_entity(space_id: UUID, entity_id: str, payload: ResetConfirmation,
                       request: Request, tenant: str = Depends(tenant_id)) -> dict[str, bool]:
    require_role(request, {"owner", "verifier"})
    await _space_exists(request, tenant, space_id)
    actor = str(getattr(request.state, "key_id", None) or tenant)
    if not await _memory(request).reset(space_id, entity_id, actor):
        raise HTTPException(404, "Entity memory not found")
    return {"reset": True}


@router.get("/spaces/{space_id}/entity-memory/{entity_id}")
@router.get("/spaces/{space_id}/entities/{entity_id}")
async def get_entity_memory(space_id: UUID, entity_id: str, request: Request,
                            tenant: str = Depends(tenant_id)) -> dict[str, object]:
    await _space_exists(request, tenant, space_id)
    row = await _memory(request).get_stats(space_id, entity_id)
    if row is None:
        raise HTTPException(404, "Entity memory not found")
    memory = _memory(request)
    weight = row.count / (row.count + memory.kappa) if row.count else 0.0
    return {**row.as_dict(), "trend": row.qualities[-20:], "shrinkage_weight": weight,
            "step_change": asdict(EntityStepChangeDetector().evaluate(entity_id, row.qualities))}
