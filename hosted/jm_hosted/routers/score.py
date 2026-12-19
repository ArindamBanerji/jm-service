"""Tenant-scoped scoring and in-memory receipt replay for the W1 fixture."""
from __future__ import annotations
import hashlib
import json
import logging
import os
import sys
from jm_hosted.score_trace import trace
from jm_hosted.score_trace import verify_debug
import numpy as np
from datetime import datetime, timezone
from time import perf_counter
from uuid import UUID, uuid4
from typing import Any, cast
from fastapi import APIRouter, Depends, Header, HTTPException
from jm_hosted._typing import Request
from fastapi.responses import JSONResponse
from jm_hosted.scoring.graduation import GraduationLedger
from jm_hosted.scoring.transfer import memory_gate_decisions
from jm_hosted.auth import tenant_id, require_role
from jm_hosted.billing.metering import ScoreLimitExceeded
from dakshineshwari_common.pii_validator import validate_no_pii
from jm_hosted.models import Score, ScoreIn
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_factors, vector
from jm_hosted.scoring.oracle import Decision
from jm_hosted.scoring.gate import autonomy, category_gate
from jm_hosted.storage import flows
from jm_hosted.routers.entities import _append_memory_event, _memory_entity
from jm_hosted.storage.entity_snapshot import build_snapshot, linked_specs
from jm_hosted.entities.relationships import memory_edges, endpoints
router = APIRouter()
_score_log = logging.getLogger("jm_hosted.score")


def _score_debug_enabled() -> bool:
    return os.environ.get("JM_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}

@router.post("/spaces/{space_id}/score", response_model=Score, status_code=201)
async def score(space_id: UUID, payload: ScoreIn, request: Request, tenant: str = Depends(tenant_id), idempotency_key: UUID = Header(alias="Idempotency-Key")) -> Score | JSONResponse:
    print("SCORE_ENTRY", file=sys.stderr, flush=True)
    started = perf_counter()
    debug = _score_debug_enabled()
    if debug:
        _score_log.info("score step=router_entry elapsed_ms=%.2f tenant=%r space_id=%r category=%r",
                        0.0, tenant, str(space_id), payload.category)
    if request.app.state.store is not None:
        print("REQUIRE_ROLE_BEFORE", file=sys.stderr, flush=True)
        require_role(request, {"owner", "scorer"})
        trace("REQUIRE_ROLE_AFTER")
        if validate_no_pii({"reference": payload.reference.model_dump()}):
            raise HTTPException(422, "Sensitive data is not allowed in reference")
        try:
            trace("BEFORE_FLOWS_SCORE")
            result = await flows.score(request.app.state.store, tenant, space_id, payload, idempotency_key, request)
            verify_debug("score_receipt_stored", receipt_id=str(result.receipt_id), table="decisions",
                         tenant=tenant, space_id=str(space_id), commit="confirmed")
            if debug:
                _score_log.info("score step=router_response elapsed_ms=%.2f status=201 replay=%r",
                                (perf_counter() - started) * 1000, getattr(request.state, "replay", False))
            if request.app.state.feedback_engine.config(tenant, space_id).enabled:
                result = result.model_copy(update={"feedback_url": f"/v1/spaces/{space_id}/feedback"})
            return result
        except ScoreLimitExceeded as exc:
            prefix = request.url.path.partition("/v1/")[0]
            return JSONResponse(status_code=429, content={**exc.body, "upgrade_url": prefix + str(exc.body["upgrade_url"])})
        except Exception as exc:
            if debug:
                _score_log.exception("score step=router_error elapsed_ms=%.2f error_type=%s",
                                     (perf_counter() - started) * 1000, type(exc).__name__)
            raise
    with request.app.state.write_lock:
        return _score_memory(space_id, payload, request, tenant, idempotency_key)


def _score_memory(space_id: UUID, payload: ScoreIn, request: Request, tenant: str, idempotency_key: UUID) -> Score:
    space = request.app.state.spaces.get((tenant, space_id))
    if space is None:
        raise HTTPException(404, "Space not found")
    snapshot = None
    if payload.entity_id is not None:
        if tenant in request.app.state.zdr_tenants:
            raise HTTPException(403, "Persistent entities are unavailable for this tenant")
        entity = _memory_entity(request, tenant, payload.entity_id)
        if entity is None:
            raise HTTPException(404, "Entity not found")
        map_row = request.app.state.entity_maps.get((tenant, space_id))
        peers = {}
        for name, spec in linked_specs(map_row["definition"] if map_row else None, entity["entity_type"], payload.category).items():
            _, end = endpoints(spec["direction"])
            edges = memory_edges(request.app.state.entity_links.values(), tenant, str(payload.entity_id),
                                 spec["relationship"], spec["direction"], spec["limit"] + 1)
            peers[name] = [(e, _memory_entity(request, tenant, e[end])) for e in edges]
        snapshot = build_snapshot(tenant=tenant, space_id=space_id, entity_id=payload.entity_id, peers=peers,
                                  category=payload.category, config=space.config, row=entity,
                                  provided_factors=payload.factors,
                                  map_definition=map_row.get("definition") if map_row else None,
                                  map_revision=map_row.get("revision") if map_row else None)
    active_epoch = request.app.state.entity_epochs.active(tenant, space_id) if payload.entity_id is not None else None
    if validate_no_pii({"reference": payload.reference.model_dump()}):
        raise HTTPException(422, "Sensitive data is not allowed in reference")
    if payload.category not in space.config.categories:
        raise HTTPException(422, "Unknown category")
    if snapshot is not None:
        factors = np.asarray(snapshot.factor_vector, dtype=np.float64)
    else:
        if payload.factors is None:
            raise HTTPException(422, "Factors are required without an entity")
        try:
            factors = vector(space.config, payload.factors)
        except (TypeError, ValueError):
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
        scoped = [d for d in memory_gate_decisions(request.app.state, tenant, space_id) if d.category == payload.category]
        prior_gate = category_gate(payload.category, scoped, request.app.state.finals,
                                   forced_closed=(tenant, space_id, payload.category) in request.app.state.regime_closed or
                                   not request.app.state.qualification_engine.gate_allowed(tenant, space_id))
        window = sorted(scoped, key=lambda d: (d.scored_at, d.receipt_id))[-100:]
        confirmed = sum(request.app.state.finals.get(d.receipt_id) == "CONFIRM" for d in window)
        tier = autonomy(prior_gate, confirmed, request.app.state.admin_act_enabled.get((tenant, space_id), False))
        receipt_id = uuid4()
        result = Score(receipt_id=receipt_id, action=ranked[0].action, ranked=ranked, confidence=ranked[0].probability,
                       category=payload.category, tier=tier, revision=space.revision)
        timeline_key = (tenant, payload.entity_id) if payload.entity_id is not None else None
        previous_events = list(request.app.state.entity_timeline.get(timeline_key, [])) if timeline_key else None
        previous_usage = request.app.state.usage_counts.get(tenant)
        try:
            brain_epoch = request.app.state.entity_epochs.active(tenant, space_id) if space.config.brain and space.config.brain.enabled else None
            request.app.state.decisions[receipt_id] = Decision(tenant=tenant, space_id=space_id, receipt_id=receipt_id,
                reference_id=payload.reference.reference_id, scored_at=datetime.now(timezone.utc),
                category=payload.category, factors=tuple(float(x) for x in factors),
                recommended_action=result.action, cold_action=cold, confidence=result.confidence,
                entity_id=payload.entity_id,
                snapshot_factors=snapshot.factor_vector if snapshot is not None else None,
                agent_id=payload.agent_id, tenant_zdr=tenant in request.app.state.zdr_tenants,
                brain_epoch=brain_epoch.epoch if brain_epoch else 0,
                epoch=active_epoch.epoch if active_epoch is not None else 0)
            request.app.state.scores[key] = {"request_hash": digest, "response": result, "live_action": result.action,
                "cold_action": cold, "reference": payload.reference.model_dump()}
            if snapshot is not None:
                request.app.state.scores[key]["entity_snapshot"] = snapshot.as_payload()
            request.app.state.usage_counts[tenant] = (previous_usage or 0) + 1
            if payload.entity_id is not None:
                _append_memory_event(request, tenant, payload.entity_id, "scored",
                                     {"receipt_id": str(receipt_id), "category": payload.category}, "api")
        except Exception:
            request.app.state.decisions.pop(receipt_id, None)
            request.app.state.scores.pop(key, None)
            if previous_usage is None:
                request.app.state.usage_counts.pop(tenant, None)
            else:
                request.app.state.usage_counts[tenant] = previous_usage
            if timeline_key is not None:
                if previous_events:
                    request.app.state.entity_timeline[timeline_key] = previous_events
                else:
                    request.app.state.entity_timeline.pop(timeline_key, None)
            raise
        if prior_gate.verified:
            scoped.append(request.app.state.decisions[receipt_id])
            post_issue = category_gate(payload.category, scoped, request.app.state.finals,
                forced_closed=(tenant, space_id, payload.category) in request.app.state.regime_closed or
                not request.app.state.qualification_engine.gate_allowed(tenant, space_id))
            ledger = request.app.state.graduation_ledgers.setdefault((tenant, space_id), GraduationLedger())
            ledger.observe(tenant, space_id, payload.category, post_issue,
                                         round((post_issue.q or 0.0) * post_issue.verified),
                                         admin_act_enabled=request.app.state.admin_act_enabled.get((tenant, space_id), False),
                                         receipt_id=receipt_id)
        if request.app.state.feedback_engine.config(tenant, space_id).enabled:
            result = result.model_copy(update={"feedback_url": f"/v1/spaces/{space_id}/feedback"})
            request.app.state.scores[key]["response"] = result
        return result
