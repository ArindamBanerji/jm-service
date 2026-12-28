"""Receipt-bound verification against trusted outcome snapshots."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from jm_hosted import expertise
from jm_hosted.timing import precedes_receipt
from jm_hosted._typing import Request
from dataclasses import asdict, replace
from jm_hosted.storage import tasks as tracking
from jm_hosted.entity_step_change import EntityStepChangeDetector

from jm_hosted.scoring.transfer import memory_gate_decisions, observe_memory_opening
from jm_hosted.auth import tenant_id, require_role
from jm_hosted.brain import JMBrain
from jm_hosted.models import Verification, VerifyIn
from jm_hosted.scoring.evidence import resolve_evidence
from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.oracle import Decision, adjudicate, learning_category, learning_factors
from jm_hosted.scoring.scorer_wrapper import build_scorer, learn_category
from jm_hosted.storage import decision_chaining, flows
from jm_hosted.routers.entities import _append_memory_event
from jm_hosted.storage.entity_hooks import create_memory_hook
from jm_hosted.routers.feedback import apply_queued_feedback
from jm_hosted.regime.integration import record_verification
from jm_hosted.scoring.graduation import record_gate_transition
from jm_hosted.drift import DriftDetector

router = APIRouter()


def _learn_decision(scorer: Any, config: Any, decision: Decision, verdict: str,
                    resolved: str | None) -> None:
    """Apply shared learning with the raw category/vector from the receipt."""
    learn_category(scorer, config, np.asarray(learning_factors(decision), dtype=np.float64),
                   category_index=config.categories.index(learning_category(decision)),
                   action_index=config.actions.index(decision.recommended_action),
                   correct=verdict == "CONFIRM",
                   gt_action_index=config.actions.index(resolved) if resolved is not None else None,
                   confidence=decision.confidence)


@router.post("/spaces/{space_id}/verify", response_model=Verification)
async def verify(space_id: UUID, payload: VerifyIn, request: Request, tenant: str = Depends(tenant_id),
                 pending_review: bool = False) -> Verification:
    if payload.receipt_id.version == 5:
        if payload.task_id:
            raise HTTPException(422, "Only issued decisions can be linked to tasks")
        from jm_hosted.routers.expertise_review import verify_hint
        return await verify_hint(request, tenant, space_id, payload)
    if request.app.state.store is not None:
        require_role(request, {"owner", "verifier"})
        result = await flows.verify(request.app.state.store, tenant, space_id, payload, request, pending_review=pending_review)
        if not getattr(request.state, "replay", False):
            await apply_queued_feedback(request, tenant, space_id)
        return result
    issued = request.app.state.decisions.get(payload.receipt_id)
    if payload.task_id or (issued and issued.task_id):
        async with request.app.state.task_lock:
            return await _verify_memory(space_id, payload, request, tenant, pending_review)
    return await _verify_memory(space_id, payload, request, tenant, pending_review)


async def _verify_memory(space_id: UUID, payload: VerifyIn, request: Request, tenant: str,
                         pending_review: bool) -> Verification:
    with request.app.state.write_lock:
        space = request.app.state.spaces.get((tenant, space_id))
        if space is None:
            raise HTTPException(404, "Space not found")
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        decision = cast(Decision | None, request.app.state.decisions.get(payload.receipt_id))
        if decision is None or decision.tenant != tenant or decision.space_id != space_id:
            raise HTTPException(404, "Receipt not found")
        if payload.executed_action not in space.config.actions:
            raise HTTPException(422, "Unknown action")
        evidence, evidence_source = resolve_evidence(request, decision, space.config.oracle_policy,
                                                     payload, space.evidence_policy)
        if evidence.observed_at != payload.observed_at:
            raise HTTPException(422, "Observation time does not match trusted evidence")
        if precedes_receipt(payload.observed_at, decision.scored_at):
            raise HTTPException(422, "Observation time is invalid")
        excluded = {"signed_evidence"}
        if payload.task_id is None:
            excluded.add("task_id")
        if payload.outcome_quality is None:
            excluded.add("outcome_quality")
        digest = hashlib.sha256(json.dumps({"request": {**payload.model_dump(mode="json", exclude=excluded),
            "observed_at": payload.observed_at.astimezone(timezone.utc).isoformat()},
            "evidence_source": evidence_source, "evidence": {
            "tenant": evidence.tenant, "receipt_id": str(evidence.receipt_id),
            "reference_id": evidence.reference_id, "evidence_id": evidence.evidence_id,
            "observed_at": evidence.observed_at.astimezone(timezone.utc).isoformat(), "state": evidence.state,
            "successful_action": evidence.successful_action}}, sort_keys=True).encode()).hexdigest()
        observation_key = (payload.receipt_id, payload.evidence_id)
        saved = request.app.state.observations.get(observation_key)
        if saved is not None:
            if saved["digest"] != digest:
                raise HTTPException(409, "Conflicting evidence replay")
            return cast(Verification, saved["response"])
        task_id = tracking.review_task(decision.task_id, payload.task_id)
        task = await tracking.for_decision(request, None, tenant, space_id, task_id) if task_id else None
        reset = request.app.state.scorer_resets.get((tenant, space_id))
        if reset is not None and decision.scored_at <= reset:
            raise HTTPException(409, "Receipt belongs to a previous scorer")
        if pending_review and payload.receipt_id in request.app.state.feedback_engine.corrected_receipts(tenant, space_id):
            raise HTTPException(409, "Correction already recorded for this receipt")
        if payload.receipt_id in request.app.state.finals:
            raise HTTPException(409, "Final judgment already exists")
        try:
            verdict, resolved = adjudicate(decision, evidence, payload.executed_action, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        except ValueError:
            raise HTTPException(422, "Evidence is not valid for this receipt") from None
        candidate_finals = dict(request.app.state.finals)
        sources = {receipt: saved["response"].evidence_source
                   for (receipt, _), saved in request.app.state.observations.items()
                   if saved["response"].verdict != "NO_LABEL"}
        if verdict != "NO_LABEL":
            candidate_finals[payload.receipt_id] = verdict
            sources[payload.receipt_id] = evidence_source
        scoped = memory_gate_decisions(request.app.state, tenant, space_id)
        raw_category = learning_category(decision)
        current_gate = category_gate(raw_category, scoped, candidate_finals, sources,
                                     forced_closed=(tenant, space_id, raw_category) in request.app.state.regime_closed or
                                     not request.app.state.qualification_engine.gate_allowed(tenant, space_id),
                                     empty_basis="attested" if space.evidence_policy == "attested_only"
                                     else "reported")
        window = sorted((d for d in scoped if d.category == raw_category),
                        key=lambda d: (d.scored_at, d.receipt_id))[-100:]
        active_epoch = request.app.state.entity_epochs.active(tenant, space_id) if decision.entity_id is not None else None
        epoch_matches = decision.entity_id is None or (active_epoch is not None and decision.epoch == active_epoch.epoch)
        learned = verdict != "NO_LABEL" and decision in window and current_gate.status == "OPEN" and epoch_matches
        if learned:
            scorer = request.app.state.scorers.setdefault((tenant, space_id), build_scorer(space.config))
            _learn_decision(scorer, space.config, decision, verdict, resolved)
            space.revision += 1
        if verdict != "NO_LABEL":
            request.app.state.finals[payload.receipt_id] = verdict
            record_verification(request, tenant, space_id, decision, verdict, payload.executed_action)
        entity_alert = None
        if verdict != "NO_LABEL" and decision.entity_memory_id is not None and payload.outcome_quality is not None:
            entity_stats = await request.app.state.entity_memory.update(space_id, decision.entity_memory_id, payload.outcome_quality)
            shift = EntityStepChangeDetector().evaluate(entity_stats.entity_id, entity_stats.qualities)
            if shift.shifted:
                entity_alert = asdict(shift)
        if verdict != "NO_LABEL":
            detector = request.app.state.drift_detectors.setdefault((tenant, space_id), DriftDetector())
            quality = payload.outcome_quality
            if quality is None:
                quality = 1.0 if verdict == "CONFIRM" else 0.0
            detector.update(quality, decision.category, decision.entity_memory_id)
        response = Verification(receipt_id=payload.receipt_id, evidence_id=payload.evidence_id, entity_alert=entity_alert,
                                outcome_quality=payload.outcome_quality,
                                verdict=verdict, resolved_action=resolved, gate=current_gate,
                                learned=learned, revision=space.revision, evidence_source=evidence_source)
        await decision_chaining.propagate(request, None, tenant, space.config, decision, payload, response)
        request.app.state.observations[observation_key] = {"digest": digest, "response": response, "at": now}
        if verdict != "NO_LABEL" and decision.entity_id and decision.expertise_source not in (None, "untrusted"):
            expertise.memory_latch(request, tenant, space_id, expertise.memory_policy(request, tenant, space_id),
                                       decision.entity_id)
        if (space.config.brain and space.config.brain.enabled and verdict != "NO_LABEL"
                and payload.outcome_quality is not None and evidence_source == "attested"
                and not decision.tenant_zdr and tenant not in request.app.state.zdr_tenants
                and decision.agent_id is None and epoch_matches):
            active = request.app.state.entity_epochs.active(tenant, space_id)
            brain = JMBrain(space.config.brain.k, memory=request.app.state.brain_records,
                            epoch=active.epoch if active else 0)
            await brain.on_decision_verified(tenant_id=tenant, space_id=str(space_id),
                receipt_id=str(payload.receipt_id), factors=dict(zip(space.config.factors, decision.factors, strict=True)),
                executed_action=payload.executed_action, outcome_quality=payload.outcome_quality,
                category=decision.category, epoch=decision.brain_epoch, partition=None)
        if verdict != "NO_LABEL" and decision.entity_id is not None:
            create_memory_hook(request, tenant_id=tenant, space_id=space_id, entity_id=decision.entity_id,
                               epoch=decision.epoch, hook_type="final_observation", receipt_id=payload.receipt_id,
                               observation_id=None, source_watermark=payload.observed_at,
                               payload={"verdict": verdict, "resolved_action": resolved,
                                        "evidence_id": payload.evidence_id},
                               applies_to_epoch=epoch_matches)
        if decision.entity_id is not None:
            _append_memory_event(request, tenant, decision.entity_id, "verified",
                                 {"receipt_id": str(payload.receipt_id), "verdict": verdict,
                                  "evidence_id": payload.evidence_id}, "api")
        if verdict != "NO_LABEL":
            for (hook_tenant, hook_space, hook_id), hook in request.app.state.webhooks.items():
                if hook_tenant == tenant and hook_space == space_id and hook["active"] and verdict in hook["events"]:
                    delivery_id = uuid4()
                    request.app.state.deliveries[delivery_id] = {
                        "id": delivery_id, "hook_id": hook_id, "observation_id": delivery_id,
                        "payload": response.model_dump(mode="json"), "attempts": 0,
                        "due_at": now, "lease_until": None, "state": "pending",
                    }
        await apply_queued_feedback(request, tenant, space_id)
        forced = (tenant, space_id, decision.category) in request.app.state.regime_closed
        observe_memory_opening(request.app.state, tenant, space_id, response.gate.status)
        await record_gate_transition(request, tenant, space_id, decision.category, response.gate,
                                     round((response.gate.q or 0.0) * response.gate.verified),
                                     admin_act_enabled=request.app.state.admin_act_enabled.get((tenant, space_id), False),
                                     receipt_id=payload.receipt_id,
                                     trigger="regime_shift" if forced else None, forced_shadow=forced)
        if task:
            request.app.state.decisions[payload.receipt_id] = replace(decision, task_id=task.id)
            await tracking.advance(request, None, tenant, task, issued=decision.task_id is None, verdict=verdict)
        return response
