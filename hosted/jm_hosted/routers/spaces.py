"""Tenant-scoped temporary space storage; JM-3 supplies PostgreSQL."""
from __future__ import annotations
from uuid import UUID, uuid4
import asyncio
from typing import cast
from fastapi import APIRouter, Depends, HTTPException, Request
from jm_hosted.auth import tenant_id, require_role
from jm_hosted.common.pii_validator import validate_no_pii, valid_machine_id
from jm_hosted.billing.tiers import enforce_space_limit
from jm_hosted.models import Space, SpaceCreate, SpacePage
from jm_hosted.scoring.scorer_wrapper import build_scorer
from jm_hosted.storage import flows
router = APIRouter()

@router.post("/spaces", response_model=Space, status_code=201)
async def create_space(payload: SpaceCreate, request: Request, tenant: str = Depends(tenant_id)) -> Space:  # type: ignore[type-arg]
    if request.app.state.store is not None:
        require_role(request, {"owner"})
    if any(not v.strip() for v in [payload.name, payload.oracle_policy, *payload.categories, *payload.actions, *payload.factors]):
        raise HTTPException(422, "Blank names are not allowed")
    if not valid_machine_id(payload.oracle_policy):
        raise HTTPException(422, "Invalid oracle policy identifier")
    if validate_no_pii({"name": payload.name, "categories": payload.categories, "actions": payload.actions, "factors": payload.factors}):
        raise HTTPException(422, "Sensitive data is not allowed in space names")
    try:
        scorer = await asyncio.to_thread(build_scorer, payload)
    except ValueError:
        raise HTTPException(422, "Invalid space axes or prior") from None
    if request.app.state.store is not None:
        return await flows.create_space(request.app.state.store, tenant, payload, request, scorer=scorer)
    store = request.app.state.spaces
    with request.app.state.write_lock:
        for (owner, _), existing in store.items():
            if owner == tenant and existing.config.name == payload.name:
                if existing.config == payload:
                    request.state.replay = True
                    return cast(Space, existing)
                raise HTTPException(409, "Space name already has another configuration")
        enforce_space_limit("free", sum(owner == tenant for owner, _ in store))
        space = Space(id=uuid4(), config=payload, revision=0,
                      evidence_policy=payload.evidence_policy)
        store[tenant, space.id] = space
        return space

@router.delete("/spaces/{space_id}", status_code=204)
async def delete_space(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> None:  # type: ignore[type-arg]
    require_role(request, {"owner"})
    if request.app.state.store is None:
        with request.app.state.write_lock:
            deleted = request.app.state.spaces.pop((tenant, space_id), None) is not None
    else:
        deleted = await request.app.state.store.delete_space(tenant, str(space_id))
    if not deleted:
        raise HTTPException(404, "Space not found")


@router.get("/spaces", response_model=SpacePage)
async def list_spaces(request: Request, tenant: str = Depends(tenant_id), limit: int = 50, cursor: UUID | None = None) -> SpacePage:  # type: ignore[type-arg]
    if limit < 1 or limit > 100:
        raise HTTPException(422, "Invalid page limit")
    if request.app.state.store is not None:
        if cursor is None:
            return await flows.list_spaces(request.app.state.store, tenant, limit)
        return await flows.list_spaces(request.app.state.store, tenant, limit, cursor)
    rows = sorted((space for (owner, _), space in request.app.state.spaces.items() if owner == tenant and (cursor is None or space.id > cursor)), key=lambda s: s.id)
    return SpacePage(items=rows[:limit], next_cursor=str(rows[limit - 1].id) if len(rows) > limit else None)
