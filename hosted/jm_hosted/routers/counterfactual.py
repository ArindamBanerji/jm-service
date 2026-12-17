"""Tenant-scoped, read-only policy trial endpoints."""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request
from pydantic import Field
from sqlalchemy import select

from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions as decision_table, observations
from jm_hosted.models import Name, Wire
from jm_hosted.routers.dashboard import _context, _space_config
from jm_hosted.scoring.counterfactual import CounterfactualEngine
from jm_hosted.scoring.oracle import Decision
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


def _enforce_rate_limit(request: Request, tenant: str) -> None:
    now = datetime.now(timezone.utc)
    windows: dict[str, deque[datetime]] = getattr(request.app.state, "counterfactual_rate_windows", None) or {}
    request.app.state.counterfactual_rate_windows = windows
    queue = windows.setdefault(tenant, deque())
    while queue and now - queue[0] >= timedelta(minutes=1):
        queue.popleft()
    if len(queue) >= _MAX_PER_MINUTE:
        raise HTTPException(429, "Counterfactual rate limit exceeded", headers={"Retry-After": "60"})
    queue.append(now)


async def _current_scorer(request: Request, tenant: str, space: Any, space_id: UUID) -> Any:
    config = _space_config(space)
    if request.app.state.store is None:
        scorer = request.app.state.scorers.get((tenant, space_id))
        return scorer if scorer is not None else build_scorer(config)
    settings = request.app.state.settings
    secret = flows._checkpoint_secret(settings, space)  # noqa: SLF001 - shared read-only checkpoint path
    return flows._scorer(space, tenant, secret)  # noqa: SLF001 - no mutation occurs during replay


async def _outcomes(request: Request, tenant: str, space_id: UUID,
                    decisions: list[Decision]) -> dict[UUID, str | None]:
    known = {decision.receipt_id: decision for decision in decisions}
    result: dict[UUID, str | None] = {}
    if request.app.state.store is None:
        for key, saved in request.app.state.observations.items():
            receipt = key[0] if isinstance(key, tuple) else key
            receipt_id = UUID(str(receipt))
            decision = known.get(receipt_id)
            response = saved.get("response")
            if decision is None or response is None or getattr(response, "verdict", None) == "NO_LABEL":
                continue
            actual = getattr(response, "resolved_action", None)
            result[receipt_id] = str(actual) if actual is not None else decision.recommended_action
        return result
    async with request.app.state.store.sessions() as session:
        rows = (await session.execute(
            select(observations.c.receipt_id, observations.c.verdict, observations.c.response)
            .join(decision_table, decision_table.c.receipt_id == observations.c.receipt_id)
            .where(decision_table.c.tenant_id == tenant, decision_table.c.space_id == str(space_id),
                   observations.c.verdict != "NO_LABEL")
        )).mappings()
        for row in rows:
            receipt_id = UUID(str(row["receipt_id"]))
            if receipt_id not in known:
                continue
            response = row["response"] if isinstance(row["response"], Mapping) else {}
            actual = response.get("resolved_action")
            result[receipt_id] = str(actual) if actual is not None else known[receipt_id].recommended_action
    return result


async def _engine(request: Request, tenant: str, space_id: UUID) -> CounterfactualEngine:
    space, rows, _ = await _context(request, tenant, space_id)
    config = _space_config(space)
    scorer = await _current_scorer(request, tenant, space, space_id)
    outcomes = await _outcomes(request, tenant, space_id, rows)
    return CounterfactualEngine(config, scorer, rows, outcomes)


@router.post("/spaces/{space_id}/counterfactual")
async def counterfactual(space_id: UUID, payload: CounterfactualRequest, request: Request,
                         tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    _enforce_rate_limit(request, tenant)
    try:
        result = (await _engine(request, tenant, space_id)).replay(
            space_id, payload.policy_override, payload.decision_window)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return result.as_dict()


@router.post("/spaces/{space_id}/counterfactual/compare")
async def counterfactual_compare(space_id: UUID, payload: CounterfactualCompareRequest, request: Request,
                                 tenant: str = Depends(tenant_id)) -> list[dict[str, Any]]:
    _enforce_rate_limit(request, tenant)
    engine = await _engine(request, tenant, space_id)
    try:
        return [engine.replay(space_id, policy.overrides, payload.decision_window).as_dict()
                for policy in payload.policies]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


__all__ = ["router"]
