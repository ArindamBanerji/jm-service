"""Scoped read-only entity factor-importance endpoint."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import numpy as np

from fastapi import APIRouter, Depends, HTTPException, Query
from jm_hosted._typing import Request
from sqlalchemy import func, select

from jm_hosted.models import SpaceCreate
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import decisions, entities, entity_epochs, observations, spaces
from jm_hosted.scoring.entity_importance import (
    importance_from_scorer, project_importance,
)
from jm_hosted.scoring.scorer_wrapper import build_scorer, importance_prior, tensor

router = APIRouter()
MINIMUM_SUPPORT = 20


def _enabled(request: Request, tenant: str) -> bool:
    settings = request.app.state.settings
    return bool(getattr(settings, "entity_features_enabled", False) or
                tenant in getattr(request.app.state, "entity_feature_tenants", set()))


def _category_index(categories: list[str], category: str) -> int:
    try:
        return categories.index(category)
    except ValueError:
        raise HTTPException(404, "Category not found") from None


def _space_config(space: Any) -> Any:
    return space.config if hasattr(space, "config") else space["config"]


def _memory_entity(request: Request, tenant: str, entity_id: UUID) -> dict[str, Any] | None:
    row = request.app.state.entities.get((tenant, entity_id))
    return row if isinstance(row, dict) else None


def _foreign_memory_entity(request: Request, tenant: str, entity_id: UUID) -> bool:
    return any(owner != tenant and candidate == entity_id
               for owner, candidate in request.app.state.entities)


def _memory_support(request: Request, tenant: str, space_id: UUID, entity_id: UUID,
                    category: str, epoch: int, agent_id: UUID | None) -> int:
    count = 0
    finals = getattr(request.app.state, "finals", {})
    for receipt_id, decision in getattr(request.app.state, "decisions", {}).items():
        if isinstance(decision, Mapping):
            value = decision
            matches = (value.get("tenant") == tenant and value.get("space_id") == space_id and
                       value.get("entity_id") == entity_id and value.get("category") == category and
                       int(value.get("epoch", 0)) == epoch)
            candidate_agent = value.get("agent_id")
        else:
            matches = (getattr(decision, "tenant", None) == tenant and
                       getattr(decision, "space_id", None) == space_id and
                       getattr(decision, "entity_id", None) == entity_id and
                       getattr(decision, "category", None) == category and
                       int(getattr(decision, "epoch", 0)) == epoch)
            candidate_agent = getattr(decision, "agent_id", None)
        if agent_id is not None and candidate_agent != agent_id:
            matches = False
        if matches and receipt_id in finals:
            count += 1
    return count


def _memory_scorer(request: Request, tenant: str, space_id: UUID, entity_id: UUID, space: Any) -> Any:
    scorers = getattr(request.app.state, "scorers", {})
    for key in ((tenant, space_id, entity_id), (tenant, space_id)):
        if key in scorers:
            return scorers[key]
    return build_scorer(_space_config(space))


def _memory_epoch(request: Request, tenant: str, space_id: UUID) -> tuple[int, int | None, Any]:
    registry = getattr(request.app.state, "entity_epochs", None)
    active = registry.active(tenant, space_id) if registry is not None else None
    if active is None:
        return 0, None, None
    return int(active.epoch), int(active.epoch), active


async def _db_entity_scope(request: Request, tenant: str, entity_id: UUID, space_id: UUID) -> Any:
    async with request.app.state.store.sessions() as session:
        row = (await session.execute(select(entities).where(
            entities.c.id == str(entity_id), entities.c.tenant_id == tenant))).mappings().first()
        if row is None:
            foreign = await session.scalar(select(func.count()).select_from(entities).where(entities.c.id == str(entity_id)))
            if foreign:
                raise HTTPException(403, "Entity belongs to another tenant")
            raise HTTPException(404, "Entity not found")
        if row["space_id"] != str(space_id):
            raise HTTPException(404, "Entity not found in space")
        return row


@router.get("/spaces/{space_id}/entities/{entity_id}/importance")
@router.get("/spaces/{space_id}/importance/{entity_id}")
async def get_importance(
    space_id: UUID,
    entity_id: UUID,
    request: Request,
    category: str = Query(..., min_length=1),
    epoch: int | None = Query(default=None, ge=0),
    agent_id: UUID | None = Query(default=None),
    tenant: str = Depends(tenant_id),
) -> dict[str, Any]:
    """Return ranked centroid displacement for one entity/category partition."""
    require_role(request, {"owner", "scorer", "verifier"})
    if not _enabled(request, tenant):
        raise HTTPException(404, "Entity features are not enabled")

    if request.app.state.store is None:
        entity = _memory_entity(request, tenant, entity_id)
        if entity is None:
            if _foreign_memory_entity(request, tenant, entity_id):
                raise HTTPException(403, "Entity belongs to another tenant")
            raise HTTPException(404, "Entity not found")
        if str(entity.get("space_id")) != str(space_id):
            raise HTTPException(404, "Entity not found in space")
        space = request.app.state.spaces.get((tenant, space_id))
        if space is None:
            raise HTTPException(404, "Space not found")
        config = _space_config(space)
        categories = list(config.categories)
        index = _category_index(categories, category)
        active_epoch, _, definition = _memory_epoch(request, tenant, space_id)
        requested_epoch = active_epoch if epoch is None else int(epoch)
        scorer = _memory_scorer(request, tenant, space_id, entity_id, space)
        support = _memory_support(request, tenant, space_id, entity_id, category, requested_epoch, agent_id)
        if support == 0:
            support = int(getattr(scorer, "verified_count", lambda _: 0)(index))
        prior = importance_prior(config, scorer, definition.prior if definition is not None else None)
        map_row = request.app.state.entity_maps.get((tenant, space_id))
        map_revision = int(map_row["revision"]) if map_row is not None else None
        projection = importance_from_scorer(
            scorer, prior, factors=list(config.factors), category=category,
            category_index=index, epoch=requested_epoch, active_epoch=active_epoch,
            supported_final_count=support, minimum_support=MINIMUM_SUPPORT,
            map_revision=map_revision)
    else:
        entity = await _db_entity_scope(request, tenant, entity_id, space_id)
        async with request.app.state.store.sessions() as session:
            space = (await session.execute(select(spaces).where(
                spaces.c.id == str(space_id), spaces.c.tenant_id == tenant))).mappings().first()
            if space is None:
                raise HTTPException(404, "Space not found")
            config = space["config"]
            categories = list(config.get("categories", []))
            index = _category_index(categories, category)
            active = (await session.execute(select(entity_epochs).where(
                entity_epochs.c.space_id == str(space_id), entity_epochs.c.tenant_id == tenant,
                entity_epochs.c.state == "active").order_by(entity_epochs.c.epoch.desc()))).mappings().first()
            active_epoch = int(active["epoch"]) if active is not None else 0
            requested_epoch = active_epoch if epoch is None else int(epoch)
            current = np.asarray(space["tensor"]).reshape(space["shape"])
            prior = active["prior"] if active is not None else space["tensor_cold"]
            if active is not None and config.get("scorer_type") == "glvq":
                prior = tensor(build_scorer(SpaceCreate.model_validate({**config, "prior": np.asarray(prior).ravel().tolist()})))
            count_query = select(func.count()).select_from(
                observations.join(decisions, observations.c.receipt_id == decisions.c.receipt_id)
            ).where(
                decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                decisions.c.entity_id == str(entity_id), decisions.c.category == category,
                decisions.c.epoch == requested_epoch, observations.c.verdict != "NO_LABEL")
            if agent_id is not None:
                count_query = count_query.where(decisions.c.agent_id == str(agent_id))
            support = int((await session.scalar(count_query)) or 0)
            map_revision = int(space["revision"]) if space["revision"] is not None else None
        projection = project_importance(
            current, prior, factors=list(config.get("factors", [])), category=category,
            category_index=index, epoch=requested_epoch, active_epoch=active_epoch,
            supported_final_count=support, minimum_support=MINIMUM_SUPPORT,
            map_revision=map_revision)

    result = projection.as_dict()
    result.update({"entity_id": str(entity_id), "space_id": str(space_id)})
    return result


__all__ = ["MINIMUM_SUPPORT", "get_importance", "router"]
