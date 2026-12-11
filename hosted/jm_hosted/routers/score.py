"""Tenant-scoped scoring and in-memory receipt replay for the W1 fixture."""
from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4
from typing import Any, cast
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from jm_hosted.auth import tenant_id, require_role
from jm_hosted.billing.metering import ScoreLimitExceeded
from dakshineshwari_common.pii_validator import validate_no_pii
from jm_hosted.models import Score, ScoreIn
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_factors, vector
from jm_hosted.scoring.oracle import Decision
from jm_hosted.scoring.gate import autonomy, category_gate
from jm_hosted.storage import flows
from jm_hosted.routers.entities import _append_memory_event
router = APIRouter()

@router.post("/spaces/{space_id}/score", response_model=Score, status_code=201)
async def score(space_id: UUID, payload: ScoreIn, request: Request, tenant: str = Depends(tenant_id), idempotency_key: UUID = Header(alias="Idempotency-Key")) -> Score | JSONResponse:  # type: ignore[type-arg]
    if request.app.state.store is not None:
        require_role(request, {"owner", "scorer"})
        if validate_no_pii({"reference": payload.reference.model_dump()}):
            raise HTTPException(422, "Sensitive data is not allowed in reference")
        try:
            return await flows.score(request.app.state.store, tenant, space_id, payload, idempotency_key, request)
        except ScoreLimitExceeded as exc:
            prefix = request.url.path.partition("/v1/")[0]
            return JSONResponse(status_code=429, content={**exc.body, "upgrade_url": prefix + str(exc.body["upgrade_url"])})
    space = request.app.state.spaces.get((tenant, space_id))
    if space is None:
        raise HTTPException(404, "Space not found")
    if payload.entity_id is not None and request.app.state.entities.get((tenant, payload.entity_id)) is None:
        raise HTTPException(404, "Entity not found")
    if validate_no_pii({"reference": payload.reference.model_dump()}):
        raise HTTPException(422, "Sensitive data is not allowed in reference")
    if payload.category not in space.config.categories:
        raise HTTPException(422, "Unknown category")
    try:
        factors = vector(space.config, payload.factors)
    except ValueError:
        raise HTTPException(422, "Invalid factor values") from None
    digest = hashlib.sha256(json.dumps(payload.model_dump(mode="json", exclude_none=True),
                                       sort_keys=True, allow_nan=False).encode()).hexdigest()
    key = (tenant, space_id, idempotency_key)
    with request.app.state.write_lock:
        saved = request.app.state.scores.get(key)
        if saved is not None:
            if saved["request_hash"] != digest:
                raise HTTPException(409, "Conflicting request replay")
            request.state.replay = True
            return cast(Score, saved["response"])
        scorer = request.app.state.scorers.setdefault((tenant, space_id), build_scorer(space.config))
        category_index = space.config.categories.index(payload.category)
        ranked = score_factors(scorer, factors, category_index)
        cold = score_factors(build_scorer(space.config), factors, category_index)[0].action
        scoped = [d for d in request.app.state.decisions.values()
                  if d.tenant == tenant and d.space_id == space_id and d.category == payload.category]
        prior_gate = category_gate(payload.category, scoped, request.app.state.finals)
        window = sorted(scoped, key=lambda d: (d.scored_at, d.receipt_id))[-100:]
        confirmed = sum(request.app.state.finals.get(d.receipt_id) == "CONFIRM" for d in window)
        tier = autonomy(prior_gate, confirmed, request.app.state.admin_act_enabled.get((tenant, space_id), False))
        receipt_id = uuid4()
        result = Score(receipt_id=receipt_id, action=ranked[0].action, ranked=ranked, confidence=ranked[0].probability,
                       category=payload.category, tier=tier, revision=space.revision)
        request.app.state.decisions[receipt_id] = Decision(tenant=tenant, space_id=space_id, receipt_id=receipt_id,
            reference_id=payload.reference.reference_id, scored_at=datetime.now(timezone.utc),
            category=payload.category, factors=tuple(float(x) for x in factors),
            recommended_action=result.action, cold_action=cold, confidence=result.confidence,
            entity_id=payload.entity_id)
        request.app.state.scores[key] = {"request_hash": digest, "response": result, "live_action": result.action,
            "cold_action": cold, "reference": payload.reference.model_dump()}
        request.app.state.usage_counts[tenant] = request.app.state.usage_counts.get(tenant, 0) + 1
        if payload.entity_id is not None:
            _append_memory_event(request, tenant, payload.entity_id, "scored",
                                 {"receipt_id": str(receipt_id), "category": payload.category}, "api")
        return result
