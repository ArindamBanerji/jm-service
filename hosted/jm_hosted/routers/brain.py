"""Tenant-scoped predictions, warnings and judgment capital."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.brain import BrainMetrics, JMBrain, PredictionResult, WarningResult
from jm_hosted.conservation import partitions
from jm_hosted.db.models import spaces
from jm_hosted.models import Name, SpaceCreate, Unit, Wire
from jm_hosted.scoring.epochs import active_epoch

router = APIRouter(prefix="/spaces/{space_id}")


class BrainQuery(Wire):
    category: Name
    factors: dict[Name, Unit]
    proposed_action: Name


def _check(config: SpaceCreate, category: str | None, query: BrainQuery | None) -> None:
    if not config.brain or not config.brain.enabled:
        raise HTTPException(403, "Brain disabled for this space")
    if category is not None and category not in config.categories:
        raise HTTPException(422, "Unknown category")
    if query and (query.proposed_action not in config.actions or query.factors.keys() != set(config.factors)):
        raise HTTPException(422, "Action or factors outside space schema")


@asynccontextmanager
async def _reader(request: Request, tenant: str, sid: UUID, category: str | None,
                  query: BrainQuery | None = None) -> AsyncIterator[tuple[JMBrain, SpaceCreate]]:
    require_role(request, {"owner", "scorer", "verifier"} if query is None else {"owner", "scorer"})
    state = request.app.state
    store = state.store
    if store is None:
        with state.write_lock:
            space = state.spaces.get((tenant, sid))
            if space is None:
                raise HTTPException(404, "Space not found")
            config: SpaceCreate = space.config
            _check(config, category, query)
            assert config.brain
            active = state.entity_epochs.active(tenant, sid)
            yield JMBrain(config.brain.k, memory=state.brain_records, epoch=active.epoch if active else 0), config
        return

    async with store.sessions() as session:
        raw = await session.scalar(select(spaces.c.config).where(
            spaces.c.id == str(sid), spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None)))
        if raw is None:
            raise HTTPException(404, "Space not found")
        config = SpaceCreate.model_validate(raw)
        _check(config, category, query)
        assert config.brain
        epoch = await active_epoch(session, str(sid))
        binding = (await session.execute(select(partitions.credentials).filter_by(
            tenant_id=tenant, key_id=request.state.key_id).order_by(
                (partitions.credentials.c.space_id == str(sid)).desc()).limit(1))).mappings().first()
        partition = None
        allowed = None
        if binding:
            if binding["space_id"] != str(sid):
                raise HTTPException(404, "Space not found")
            partition = binding["agent_id"]
            agent = (await session.execute(select(partitions.registry).filter_by(
                tenant_id=tenant, space_id=str(sid), agent_id=partition, status="active"))).mappings().first()
            if not state.settings.jm_v3_agents or not binding["active"] or not agent:
                raise HTTPException(403, "Partition unavailable")
            allowed = set(agent["allowed_categories"])
            if category is not None and category not in allowed:
                raise HTTPException(403, "Category outside authorized partition")
            if query and not set(config.factors) <= set(agent["read_fields"]):
                raise HTTPException(403, "Factors outside authorized partition")
        yield JMBrain(config.brain.k, session=session, epoch=epoch["epoch"] if epoch else 0,
                      partition=partition, categories=allowed), config


@router.post("/predict")
async def predict(space_id: UUID, payload: BrainQuery, request: Request,
                  tenant: str = Depends(tenant_id)) -> PredictionResult:
    async with _reader(request, tenant, space_id, payload.category, payload) as (brain, config):
        return await brain.predict_outcome(tenant_id=tenant, space_id=str(space_id), category=payload.category,
            factors={name: payload.factors[name] for name in config.factors}, proposed_action=payload.proposed_action)


@router.post("/warn")
async def warn(space_id: UUID, payload: BrainQuery, request: Request,
               tenant: str = Depends(tenant_id)) -> WarningResult:
    async with _reader(request, tenant, space_id, payload.category, payload) as (brain, config):
        assert config.brain
        return await brain.flag_risky(tenant_id=tenant, space_id=str(space_id), category=payload.category,
            factors={name: payload.factors[name] for name in config.factors}, proposed_action=payload.proposed_action,
            risk_threshold=config.brain.risk_threshold)


@router.get("/brain")
async def metrics(space_id: UUID, request: Request, category: str | None = None,
                  tenant: str = Depends(tenant_id)) -> BrainMetrics:
    async with _reader(request, tenant, space_id, category) as (brain, _):
        return await brain.get_metrics(tenant_id=tenant, space_id=str(space_id), category=category)
