"""Read-only Entity Memory views."""
from __future__ import annotations

from uuid import UUID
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


@router.get("/spaces/{space_id}/entities/{entity_id}")
async def get_entity_memory(space_id: UUID, entity_id: str, request: Request,
                            tenant: str = Depends(tenant_id)) -> dict[str, object]:
    await _space_exists(request, tenant, space_id)
    row = await _memory(request).get_stats(space_id, entity_id)
    if row is None:
        raise HTTPException(404, "Entity memory not found")
    return row.as_dict()
