"""Tenant-scoped, read-only policy trial endpoints."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from hashlib import sha256
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from jm_hosted.middleware.errors import RateLimited
from jm_hosted._typing import Request
from pydantic import Field
from sqlalchemy import select, text

from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions as decision_table, observations, spaces
from jm_hosted.models import Name, SpaceCreate, Wire
from jm_hosted.routers.dashboard import _memory_space
from jm_hosted.scoring.counterfactual import CounterfactualEngine
from jm_hosted.scoring.scorer_wrapper import build_scorer
from jm_hosted.storage import flows

router = APIRouter()
_MAX_PER_MINUTE = 10


class CounterfactualRequest(Wire):
    policy_override: dict[str, Any] = Field(default_factory=dict)
    decision_window: int = Field(default=200, ge=0, le=1000)


class ComparePolicy(Wire):
    name: Name
    overrides: dict[str, Any] = Field(default_factory=dict)


class CounterfactualCompareRequest(Wire):
    policies: list[ComparePolicy] = Field(min_length=1, max_length=3)
    decision_window: int = Field(default=200, ge=0, le=1000)


async def _enforce_rate_limit(request: Request, tenant: str) -> None:
    if getattr(request.state, "rate_limit_exempt", False):
        return
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    store = request.app.state.store
    if store is not None:
        bucket = sha256(tenant.encode()).hexdigest()
        retry = await store.rolling_retry_after("/counterfactual", bucket, _MAX_PER_MINUTE, timedelta(minutes=1), now)
        if retry:
            raise RateLimited("Counterfactual rate limit exceeded", retry)
        return
    with request.app.state.write_lock:
        windows = request.app.state.counterfactual_rate_windows
        queue = windows.setdefault(tenant, deque())
        while queue and now - queue[0] >= timedelta(minutes=1):
            queue.popleft()
        if len(queue) >= _MAX_PER_MINUTE:
            raise RateLimited("Counterfactual rate limit exceeded")
        queue.append(now)


async def _engine(request: Request, tenant: str, space_id: UUID, window: int) -> CounterfactualEngine:
    if request.app.state.store is None:
        with request.app.state.write_lock:
            space = _memory_space(request, tenant, space_id)
            scorer = request.app.state.scorers.get((tenant, space_id)) or build_scorer(space.config)
            rows = sorted((d for d in request.app.state.decisions.values()
                           if d.tenant == tenant and d.space_id == space_id),
                          key=lambda d: (d.scored_at, d.receipt_id))[-window:] if window else []
            known = {d.receipt_id: d for d in rows}
            outcomes: dict[UUID, str | None] = {}
            for (receipt, _), saved in request.app.state.observations.items():
                response = saved["response"]
                if receipt in known and response.verdict != "NO_LABEL":
                    outcomes[receipt] = response.resolved_action or known[receipt].recommended_action
            closed = {c for c in space.config.categories if (tenant, space_id, c) in request.app.state.regime_closed
                      or not request.app.state.qualification_engine.gate_allowed(tenant, space_id)}
            return CounterfactualEngine(space.config, deepcopy(scorer), rows, outcomes, closed_categories=closed)
    # Use one snapshot for the checkpoint, receipts, closure state and outcomes.
    async with request.app.state.store.sessions() as session:
        if session.get_bind().dialect.name == "postgresql":
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        else:
            await session.execute(text("BEGIN"))
        space_row = (await session.execute(select(spaces).where(spaces.c.tenant_id == tenant,
            spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)))).mappings().first()
        if space_row is None:
            raise HTTPException(404, "Space not found")
        config = SpaceCreate.model_validate(space_row["config"])
        settings = request.app.state.settings
        scorer = flows._scorer(space_row, tenant, flows._checkpoint_secret(settings, space_row))
        selected = (await session.execute(select(decision_table).where(decision_table.c.tenant_id == tenant,
            decision_table.c.space_id == str(space_id)).order_by(decision_table.c.scored_at.desc(),
                decision_table.c.receipt_id.desc()).limit(window))).mappings()
        rows = [flows._decision(row, tenant) for row in selected]
        closed = {c for c in config.categories if await flows._durable_gate_closure(session, request, tenant, space_id, c)}
        outcomes = {}
        if rows:
            by_id = {d.receipt_id: d for d in rows}
            observed = await session.execute(select(observations.c.receipt_id, observations.c.resolved_action)
                .where(observations.c.receipt_id.in_([str(key) for key in by_id]), observations.c.verdict != "NO_LABEL"))
            for receipt, action in observed:
                identifier = UUID(str(receipt))
                outcomes[identifier] = action or by_id[identifier].recommended_action
        return CounterfactualEngine(config, scorer, rows, outcomes, closed_categories=closed)


@router.post("/spaces/{space_id}/counterfactual")
async def counterfactual(space_id: UUID, payload: CounterfactualRequest, request: Request,
                         tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    await _enforce_rate_limit(request, tenant)
    try:
        result = (await _engine(request, tenant, space_id, payload.decision_window)).replay(
            space_id, payload.policy_override, payload.decision_window)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return result.as_dict()


@router.post("/spaces/{space_id}/counterfactual/compare")
async def counterfactual_compare(space_id: UUID, payload: CounterfactualCompareRequest, request: Request,
                                 tenant: str = Depends(tenant_id)) -> list[dict[str, Any]]:
    await _enforce_rate_limit(request, tenant)
    engine = await _engine(request, tenant, space_id, payload.decision_window)
    try:
        return [{"name": policy.name, **engine.replay(space_id, policy.overrides, payload.decision_window).as_dict()}
                for policy in payload.policies]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


__all__ = ["router"]
