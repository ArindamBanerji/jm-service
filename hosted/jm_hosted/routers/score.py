"""Tenant-scoped scoring and in-memory receipt replay for the W1 fixture."""
from __future__ import annotations
import hashlib
import json
from jm_hosted import expertise
from jm_hosted.score_trace import trace
from dataclasses import replace
from jm_hosted.storage import decision_chaining
import numpy as np
from datetime import date, datetime, timezone
from uuid import UUID, uuid4
from typing import cast
from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import access_plan, billing_scope, gate
from fastapi.responses import JSONResponse
from jm_hosted.scoring.graduation import GraduationLedger
from jm_hosted.scoring.transfer import memory_gate_decisions, observe_memory_opening
from jm_hosted.auth import tenant_id, require_role
from jm_hosted.billing.metering import ScoreLimitExceeded
from jm_hosted.contracts import IdempotencyKey
from jm_hosted.models import ExplicitScoreIn, RoutedScore, RoutedScoreIn, Score, ScoreIn
from jm_hosted.routers.spaces import memory_policy, resolve_policy
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_category, vector
from jm_hosted.scoring.oracle import Decision
from jm_hosted.scoring.gate import autonomy, category_gate
from jm_hosted.storage import flows
from jm_hosted.storage import tasks as tracking
from jm_hosted.routers.entities import _append_memory_event, _memory_entity
from jm_hosted.storage.entity_snapshot import build_snapshot, linked_specs
from jm_hosted.entities.relationships import memory_edges, endpoints
from jm_hosted.entity_memory import EntityMemoryStore
router = APIRouter()


def _persistent_uuid(value: UUID | str | None) -> UUID | None:
    if value is None: return None
    if isinstance(value, UUID): return value
    try: return UUID(value)
    except (ValueError, AttributeError): return None

@router.post("/spaces/{space_id}/score", response_model=Score, status_code=201)
async def score(space_id: UUID, payload: ExplicitScoreIn, request: Request, idempotency_key: IdempotencyKey, tenant: str = Depends(tenant_id)) -> Score | JSONResponse:
    return await issue_score(space_id, ScoreIn.model_validate(payload.model_dump()), request, idempotency_key, tenant)


@router.post("/score", response_model=RoutedScore, status_code=201)
async def routed_score(payload: RoutedScoreIn, request: Request, idempotency_key: IdempotencyKey,
                       tenant: str = Depends(tenant_id)) -> RoutedScore | JSONResponse:
    gate.require(access_plan(request), "policy_routing")
    require_role(request, {"owner", "scorer"})
    space = await resolve_policy(request, tenant, payload.as_of)
    body = ScoreIn.model_validate(payload.model_dump(exclude={"as_of"}))
    result = await issue_score(space.id, body, request, idempotency_key, tenant, as_of=payload.as_of)
    if isinstance(result, JSONResponse):
        return result
    return RoutedScore(**result.model_dump(), routed_space_id=space.id, routed_space_name=space.config.name)


async def issue_score(space_id: UUID, payload: ScoreIn, request: Request, idempotency_key: UUID,
                 tenant: str, *, as_of: date | None = None) -> Score | JSONResponse:
    if isinstance(payload.entity_id, str) and _persistent_uuid(payload.entity_id) is None:
        gate.require(access_plan(request), "entity_memory")
    trace("score step=router_entry")
    if request.app.state.store is not None:
        require_role(request, {"owner", "scorer"})
        trace("REQUIRE_ROLE_AFTER")
        try:
            trace("BEFORE_FLOWS_SCORE")
            result = await flows.score(request.app.state.store, tenant, space_id, payload, idempotency_key, request, as_of=as_of)
            if request.app.state.feedback_engine.config(tenant, space_id).enabled:
                result = result.model_copy(update={"feedback_url": f"/v1/spaces/{space_id}/feedback"})
            return result
        except ScoreLimitExceeded as exc:
            return JSONResponse(status_code=429, headers={"Retry-After": str(exc.retry_after)}, content=exc.body)
    if payload.task_id:
        async with request.app.state.task_lock:
            if as_of is not None and memory_policy(request, tenant, as_of).id != space_id:
                raise HTTPException(409, "Policy changed during scoring")
            key = (tenant, space_id, payload.task_id)
            existing = key in request.app.state.tasks
            try:
                return await _score_memory(space_id, payload, request, tenant, idempotency_key)
            except Exception:
                if not existing:
                    request.app.state.tasks.pop(key, None)
                raise
    with request.app.state.write_lock:
        if as_of is not None and memory_policy(request, tenant, as_of).id != space_id:
            raise HTTPException(409, "Policy changed during scoring")
        return await _score_memory(space_id, payload, request, tenant, idempotency_key)


async def _score_memory(space_id: UUID, payload: ScoreIn, request: Request, tenant: str, idempotency_key: UUID) -> Score:
    space = request.app.state.spaces.get((tenant, space_id))
    if space is None:
        raise HTTPException(404, "Space not found")
    incoming = {} if tenant in request.app.state.zdr_tenants or not gate.check(access_plan(request), "chaining") else decision_chaining.memory_inputs(
        request, tenant, space_id, payload.reference.reference_id, space.config)
    supplied = {**(payload.factors or {}), **incoming} if incoming else payload.factors
    snapshot = None
    raw_factors: np.ndarray | None = None
    if supplied is not None:
        try:
            raw_factors = vector(space.config, supplied)
        except (TypeError, ValueError):
            raise HTTPException(422, "Invalid factor values") from None
    persistent_entity_id = _persistent_uuid(payload.entity_id)
    memory_entity_id = None if persistent_entity_id is not None else (payload.entity_id if isinstance(payload.entity_id, str) else None)
    if persistent_entity_id is not None:
        if tenant in request.app.state.zdr_tenants:
            raise HTTPException(403, "Persistent entities are unavailable for this tenant")
        entity = _memory_entity(request, tenant, persistent_entity_id)
        if entity is None:
            raise HTTPException(404, "Entity not found")
        map_row = request.app.state.entity_maps.get((tenant, space_id))
        peers = {}
        for name, spec in linked_specs(map_row["definition"] if map_row else None, entity["entity_type"], payload.category).items():
            _, end = endpoints(spec["direction"])
            edges = memory_edges(request.app.state.entity_links.values(), tenant, str(persistent_entity_id),
                                 spec["relationship"], spec["direction"], spec["limit"] + 1)
            peers[name] = [(e, _memory_entity(request, tenant, e[end])) for e in edges]
        snapshot = build_snapshot(tenant=tenant, space_id=space_id, entity_id=persistent_entity_id, peers=peers,
                                  category=payload.category, config=space.config, row=entity,
                                  provided_factors=supplied,
                                  map_definition=map_row.get("definition") if map_row else None,
                                  map_revision=map_row.get("revision") if map_row else None)
        if raw_factors is not None:
            snapshot = replace(snapshot, raw_factor_vector=tuple(float(x) for x in raw_factors))
    active_epoch = request.app.state.entity_epochs.active(tenant, space_id) if persistent_entity_id is not None else None
    if payload.category not in space.config.categories:
        raise HTTPException(422, "Unknown category")
    if snapshot is not None:
        if incoming:
            values = dict(zip(space.config.factors, snapshot.factor_vector, strict=True))
            snapshot = replace(snapshot, factor_vector=tuple(vector(space.config, {**values, **incoming})))
        factors = np.asarray(snapshot.factor_vector, dtype=np.float64)
    else:
        if supplied is None:
            raise HTTPException(422, "Factors are required without an entity")
        try:
            factors = vector(space.config, supplied)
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
        task = (await tracking.for_decision(request, None, tenant, space_id, payload.task_id, allow_create=True)
                if payload.task_id else None)
        from jm_hosted.billing.tiers import tier as billing_tier
        now = datetime.now(timezone.utc)
        period_key = (tenant, now.date().replace(day=1))
        plan = access_plan(request)
        limit = billing_tier(plan, billing_scope(request, tenant)).decision_limit
        used = request.app.state.monthly_scores.get(period_key, 0)
        if limit is not None and used >= limit:
            raise ScoreLimitExceeded(tenant, plan, limit, now, used)
        cap = gate.entity_limit(plan)
        if memory_entity_id is not None and cap is not None:
            known = {d.entity_memory_id for d in request.app.state.decisions.values()
                     if d.tenant == tenant and d.space_id == space_id and d.entity_memory_id is not None}
            if memory_entity_id not in known and len(known) >= cap:
                raise HTTPException(403, {"error": "entity_limit_reached", "required_tier": "pro",
                                          "upgrade_url": "/jm/brain/#pricing"})
        scorer = request.app.state.scorers.setdefault((tenant, space_id), build_scorer(space.config))
        category_index = space.config.categories.index(payload.category)
        ranked = score_category(scorer, factors, category_index, space.config)
        cold = score_category(build_scorer(space.config), factors, category_index, space.config)[0].action
        entity_offset = 0.0
        entity_stats = None
        if memory_entity_id is not None:
            entity_memory: EntityMemoryStore = request.app.state.entity_memory
            entity_offset = await entity_memory.get_offset(space_id, memory_entity_id)
            stats = await entity_memory.get_stats(space_id, memory_entity_id)
            if stats is not None:
                entity_stats = {"count": stats.count, "mean": stats.mean}
            if entity_offset:
                adjusted = max(0.0, min(1.0, ranked[0].probability + entity_offset))
                ranked[0] = ranked[0].model_copy(update={"probability": adjusted})
        scoped = [d for d in memory_gate_decisions(request.app.state, tenant, space_id) if d.category == payload.category]
        prior_gate = category_gate(payload.category, scoped, request.app.state.finals,
                                   forced_closed=(tenant, space_id, payload.category) in request.app.state.regime_closed or
                                   not request.app.state.qualification_engine.gate_allowed(tenant, space_id))
        window = sorted(scoped, key=lambda d: (d.scored_at, d.receipt_id))[-100:]
        confirmed = sum(request.app.state.finals.get(d.receipt_id) == "CONFIRM" for d in window)
        tier = autonomy(prior_gate, confirmed, request.app.state.admin_act_enabled.get((tenant, space_id), False))
        receipt_id = uuid4()
        result = Score(task_id=payload.task_id, propagated_factors=incoming, receipt_id=receipt_id, action=ranked[0].action, ranked=ranked, confidence=ranked[0].probability,
                       category=payload.category, tier=tier, revision=space.revision,
                       entity_offset=entity_offset, entity_count=int(entity_stats["count"]) if entity_stats else 0,
                       entity_stats=entity_stats)
        timeline_key = (tenant, persistent_entity_id) if persistent_entity_id is not None else None
        previous_events = list(request.app.state.entity_timeline.get(timeline_key, [])) if timeline_key else None
        previous_usage = request.app.state.usage_counts.get(tenant)
        try:
            brain_epoch = request.app.state.entity_epochs.active(tenant, space_id) if space.config.brain and space.config.brain.enabled else None
            request.app.state.decisions[receipt_id] = Decision(tenant=tenant, space_id=space_id, receipt_id=receipt_id,
                expertise_source=(expertise.attribution(expertise.memory_policy(request, tenant, space_id),
                                  expertise.issuer(request, tenant)) if (tenant, space_id) in request.app.state.expertise_policies
                                  and tenant not in request.app.state.zdr_tenants else None),
                reference_tags=tuple(payload.reference.reference_tags),
                reference_id=payload.reference.reference_id, scored_at=datetime.now(timezone.utc),  # TIMING-SAFE: server-owned UTC timestamp
                category=payload.category, factors=tuple(float(x) for x in factors),
                recommended_action=result.action, cold_action=cold, confidence=result.confidence,
                entity_id=persistent_entity_id,
                entity_memory_id=memory_entity_id,
                snapshot_factors=snapshot.factor_vector if snapshot is not None else None,
                 raw_factors=tuple(float(x) for x in (raw_factors if raw_factors is not None else factors)),
                agent_id=payload.agent_id, task_id=payload.task_id, tenant_zdr=tenant in request.app.state.zdr_tenants,
                brain_epoch=brain_epoch.epoch if brain_epoch else 0,
                epoch=active_epoch.epoch if active_epoch is not None else 0)
            request.app.state.scores[key] = {"request_hash": digest, "response": result, "live_action": result.action,
                "cold_action": cold, "reference": payload.reference.model_dump()}
            if snapshot is not None:
                request.app.state.scores[key]["entity_snapshot"] = snapshot.as_payload()
            request.app.state.usage_counts[tenant] = (previous_usage or 0) + 1
            if persistent_entity_id is not None:
                _append_memory_event(request, tenant, persistent_entity_id, "scored",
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
        request.app.state.monthly_scores[period_key] = used + 1
        if prior_gate.verified:
            scoped.append(request.app.state.decisions[receipt_id])
            post_issue = category_gate(payload.category, scoped, request.app.state.finals,
                forced_closed=(tenant, space_id, payload.category) in request.app.state.regime_closed or
                not request.app.state.qualification_engine.gate_allowed(tenant, space_id))
            ledger = request.app.state.graduation_ledgers.setdefault((tenant, space_id), GraduationLedger())
            observe_memory_opening(request.app.state, tenant, space_id, post_issue.status)
            ledger.observe(tenant, space_id, payload.category, post_issue,
                                         round((post_issue.q or 0.0) * post_issue.verified),
                                         admin_act_enabled=request.app.state.admin_act_enabled.get((tenant, space_id), False),
                                         receipt_id=receipt_id)
        if request.app.state.feedback_engine.config(tenant, space_id).enabled:
            result = result.model_copy(update={"feedback_url": f"/v1/spaces/{space_id}/feedback"})
            request.app.state.scores[key]["response"] = result
        if task:
            await tracking.advance(request, None, tenant, task, issued=True)
        return result
