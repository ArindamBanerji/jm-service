"""Tenant- and space-scoped expert feedback routes."""
from __future__ import annotations

from jm_hosted.scoring.scorer_wrapper import tensor
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from jm_hosted._typing import Request
from pydantic import AfterValidator, Field
from jm_hosted.contracts import screen_text
from jm_hosted.feedback import reviews
from jm_hosted.routers.uncertainty import QueueSort, ranked_pending, rolling_budget
from sqlalchemy import Boolean, Float, Integer, case, column, func, insert, select, table, update

from jm_hosted.db.models import uuid_type, timestamp
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.feedback.contracts import FeedbackConfig, FeedbackEvent, FeedbackStats
from jm_hosted.feedback.engine import (DuplicateCorrectionError, FeedbackDisabledError, FeedbackEngine, ReceiptContext)
from jm_hosted.db.models import decisions, observations, spaces
from jm_hosted.models import SpaceCreate, Wire
from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.transfer import memory_gate_decisions

from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring.checkpoint import capture, mac
from jm_hosted.storage import flows
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter()

_feedback_config_meta = table(
    "feedback_config", column("tenant_id", uuid_type), column("space_id", uuid_type),
    column("implicit_weight", Float), column("explicit_weight", Float),
    column("min_feedback_before_update", Integer), column("enabled", Boolean),
    column("updated_at", timestamp))
feedback_config = _feedback_config_meta
feedback_events = reviews.events


class ExplicitFeedbackIn(Wire):
    receipt_id: UUID
    correct_action: str = Field(min_length=1, max_length=128)
    reason: Annotated[str, Field(max_length=500), AfterValidator(screen_text)] | None = None
    queue_review: bool = False


class ImplicitFeedbackIn(Wire):
    receipt_id: UUID
    signal_type: Literal["accepted", "overridden"]
    chosen_action: str | None = Field(default=None, max_length=128)


class FeedbackConfigPatch(Wire):
    implicit_weight: float | None = Field(default=None, ge=0, le=1)
    explicit_weight: float | None = Field(default=None, ge=0, le=1)
    min_feedback_before_update: int | None = Field(default=None, ge=1, le=1000)
    enabled: bool | None = None


def _engine(request: Request) -> FeedbackEngine:
    return cast(FeedbackEngine, request.app.state.feedback_engine)


def _space_config(request: Request, tenant: str, space_id: UUID) -> Any:
    space = request.app.state.spaces.get((tenant, space_id))
    if space is None:
        raise HTTPException(404, "Space not found")
    return space


def _memory_context(request: Request, tenant: str, space_id: UUID, receipt_id: UUID) -> ReceiptContext:
    decision = request.app.state.decisions.get(receipt_id)
    if decision is None or decision.tenant != tenant or decision.space_id != space_id:
        raise HTTPException(404, "Receipt not found")
    reset = request.app.state.scorer_resets.get((tenant, space_id))
    if reset is not None and decision.scored_at <= reset:
        raise HTTPException(409, "Receipt belongs to a previous scorer")
    space = _space_config(request, tenant, space_id)
    score = next((item["response"] for item in request.app.state.scores.values()
                  if item.get("response").receipt_id == receipt_id), None)
    ranked = tuple(item.action for item in score.ranked) if score is not None else ()
    return ReceiptContext(receipt_id=receipt_id, tenant_id=tenant, space_id=space_id,
                          category=decision.category,
                          category_index=space.config.categories.index(decision.category),
                          scored_action=decision.recommended_action,
                          factors=tuple(float(value) for value in decision.factors),
                          actions=tuple(space.config.actions), ranked_actions=ranked)


async def _db_context(request: Request, tenant: str, space_id: UUID, receipt_id: UUID) -> ReceiptContext:
    row = await request.app.state.store.decision(tenant, str(receipt_id))
    if row is None or str(row["space_id"]) != str(space_id):
        raise HTTPException(404, "Receipt not found")
    space_row = await request.app.state.store.space(tenant, str(space_id))
    if space_row is None:
        raise HTTPException(404, "Space not found")
    if space_row["scorer_reset_at"] is not None and row["scored_at"] <= space_row["scorer_reset_at"]:
        raise HTTPException(409, "Receipt belongs to a previous scorer")
    config = SpaceCreate.model_validate(space_row["config"])
    factors = receipt_factors(row.get("factors"), tenant, str(receipt_id))
    if factors is None:
        raise HTTPException(403, "Feedback learning is unavailable for ZDR receipts")
    ranked = tuple(item["action"] for item in row["score_response"].get("ranked", []))
    return ReceiptContext(receipt_id=receipt_id, tenant_id=tenant, space_id=space_id,
                          category=str(row["category"]),
                          category_index=config.categories.index(str(row["category"])),
                          scored_action=str(row["action"]), factors=tuple(float(value) for value in factors),
                          actions=tuple(config.actions), ranked_actions=ranked)


async def _context(request: Request, tenant: str, space_id: UUID, receipt_id: UUID) -> ReceiptContext:
    if request.app.state.store is None:
        return _memory_context(request, tenant, space_id, receipt_id)
    return await _db_context(request, tenant, space_id, receipt_id)


def _memory_gate(request: Request, context: ReceiptContext) -> str:
    decisions = memory_gate_decisions(request.app.state, context.tenant_id, context.space_id)
    sources = {receipt: saved["response"].evidence_source
               for (receipt, _), saved in request.app.state.observations.items()
               if saved["response"].verdict != "NO_LABEL"}
    return category_gate(context.category, decisions, request.app.state.finals, sources,
                         forced_closed=((context.tenant_id, context.space_id, context.category)
                                        in request.app.state.regime_closed or
                                        not request.app.state.qualification_engine.gate_allowed(
                                            context.tenant_id, context.space_id))).status


async def _gate_status(request: Request, context: ReceiptContext) -> str:
    if request.app.state.store is None:
        return _memory_gate(request, context)
    view = await flows.gate(request.app.state.store, context.tenant_id, context.space_id, request)
    return next((item.status for item in view.categories if item.category == context.category), "CLOSED")


async def _db_config(request: Request, tenant: str, space_id: UUID) -> FeedbackConfig | None:
    async with request.app.state.store.sessions() as session:
        result = (await session.execute(select(feedback_config).where(
            feedback_config.c.tenant_id == tenant, feedback_config.c.space_id == str(space_id)))).mappings().first()
    config = (FeedbackConfig.model_validate({key: result[key] for key in (
        "implicit_weight", "explicit_weight", "min_feedback_before_update", "enabled")})
              if result is not None else None)
    return config


async def _save_db_config(request: Request, tenant: str, space_id: UUID,
                          patch: FeedbackConfigPatch) -> FeedbackConfig:
    from jm_hosted.db.models import spaces

    async with request.app.state.store.space_write(tenant) as session:
        space = await session.scalar(select(spaces.c.id).where(
            spaces.c.id == str(space_id), spaces.c.tenant_id == tenant,
            spaces.c.deleted_at.is_(None)).with_for_update())
        if space is None:
            raise HTTPException(404, "Space not found")
        scope = (feedback_config.c.tenant_id == tenant, feedback_config.c.space_id == str(space_id))
        existing = (await session.execute(select(feedback_config).where(*scope))).mappings().first()
        values = FeedbackConfig().model_dump()
        if existing is not None:
            values.update({key: existing[key] for key in values})
        values.update(patch.model_dump(exclude_none=True))
        config = FeedbackConfig.model_validate(values)
        if existing is None:
            await session.execute(insert(feedback_config).values(
                tenant_id=tenant, space_id=str(space_id), **config.model_dump()))
        else:
            await session.execute(update(feedback_config).where(*scope).values(
                updated_at=datetime.now(timezone.utc), **config.model_dump()))  # TIMING-SAFE: server-owned UTC timestamp
    return config


async def _persist_db_event(request: Request, tenant: str, space_id: UUID, context: ReceiptContext,
                            engine: FeedbackEngine, record: Callable[[list[str] | None], dict[str, Any]],
                            explicit: bool) -> dict[str, Any]:
    async with request.app.state.store.space_write(tenant) as session:
        reset = await session.scalar(select(spaces.c.scorer_reset_at).where(
            spaces.c.tenant_id == tenant, spaces.c.id == str(space_id)).with_for_update())
        if reset is not None:
            issued = await session.scalar(select(decisions.c.scored_at).filter_by(
                tenant_id=tenant, space_id=str(space_id), receipt_id=str(context.receipt_id)))
            if issued is None or issued <= reset:
                raise HTTPException(409, "Receipt belongs to a previous scorer")
        c = feedback_events.c
        scope = (c.tenant_id == tenant, c.space_id == str(space_id), c.receipt_id == str(context.receipt_id))
        prior = None
        if context.queue_review and await session.scalar(select(observations.c.id).where(
                observations.c.receipt_id == str(context.receipt_id), observations.c.verdict != "NO_LABEL")):
            raise HTTPException(409, "Final judgment already exists")
        if explicit:
            actions = select(c.preferred_action).where(
                *scope, c.feedback_type == "explicit_correction").order_by(c.created_at, c.id)
            prior = list((await session.scalars(actions)).all())
        result = record(prior)
        event = engine.event(tenant, space_id, result["event_id"])
        assert event is not None
        event_id = event.event_id
        if not explicit:
            existing = (await session.execute(select(c.id, c.applied).where(
                *scope, c.feedback_type == event.feedback_type, c.preferred_action == event.preferred_action,
                c.rejected_action == event.rejected_action))).mappings().first()
            if existing is not None:
                result["event_id"] = UUID(str(existing["id"]))
                result["applied"] = bool(existing["applied"])
                return result
        await session.execute(insert(feedback_events).values(
            id=str(event_id), tenant_id=tenant, space_id=str(space_id), receipt_id=str(context.receipt_id),
            reviewer_id=context.reviewer_id, feedback_type=event.feedback_type, preferred_action=event.preferred_action,
            rejected_action=event.rejected_action, weight=event.weight,
            context=seal(event.context or {}, tenant, f"feedback.context:{event_id}"), applied=bool(result.get("applied")),
            created_at=event.created_at or datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
        return result


async def _process(request: Request, tenant: str, space_id: UUID, context: ReceiptContext,
                   operation: Callable[[FeedbackEngine, str, list[str] | None], dict[str, Any]],
                   *, explicit: bool) -> dict[str, Any]:
    engine = _engine(request)
    gate = await _gate_status(request, context)
    if request.app.state.store is not None:
        # Stage only this receipt. Durable learning restores and commits the checkpoint under lock.
        engine = FeedbackEngine()
        config = await _db_config(request, tenant, space_id)
        if config is None and explicit and gate != "OPEN" and not context.queue_review:
            raise HTTPException(409, "Explicit feedback requires an OPEN category gate")
        if config is None:
            config = FeedbackConfig(enabled=explicit, min_feedback_before_update=1)
        engine.set_config(tenant, space_id, config)
    if request.app.state.store is None:
        scorer = request.app.state.scorers.get((tenant, space_id))
        if scorer is not None:
            engine.register_scorer(tenant, space_id, scorer)

    def record(prior: list[str] | None) -> dict[str, Any]:
        try:
            return operation(engine, gate, prior)
        except DuplicateCorrectionError as exc:
            raise HTTPException(409, str(exc)) from exc
        except FeedbackDisabledError as exc:
            raise HTTPException(403, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    if request.app.state.store is None:
        with request.app.state.write_lock:
            reset = request.app.state.scorer_resets.get((tenant, space_id))
            if reset is not None and request.app.state.decisions[context.receipt_id].scored_at <= reset:
                raise HTTPException(409, "Receipt belongs to a previous scorer")
            if context.queue_review and context.receipt_id in request.app.state.finals:
                raise HTTPException(409, "Final judgment already exists")
            return record(None)
    result = await _persist_db_event(request, tenant, space_id, context, engine, record, explicit)
    await apply_queued_feedback(request, tenant, space_id)
    async with request.app.state.store.sessions() as session:
        result["applied"] = bool(await session.scalar(select(feedback_events.c.applied).where(
            feedback_events.c.tenant_id == tenant, feedback_events.c.space_id == str(space_id),
            feedback_events.c.id == str(result["event_id"]))))
    return result


@router.post("/spaces/{space_id}/feedback")
async def submit_feedback(space_id: UUID, payload: ExplicitFeedbackIn, request: Request,
                          tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner", "verifier"})
    context = await _context(request, tenant, space_id, payload.receipt_id)
    context = replace(context, reviewer_id=reviews.reviewer(request, tenant), reason=payload.reason,
                      queue_review=payload.queue_review)
    return await _process(request, tenant, space_id, context,
                          lambda engine, gate, prior: engine.process_explicit_correction(
                              payload.receipt_id, payload.correct_action, receipt=context,
                              tenant_id=tenant, space_id=space_id, gate_status=gate, prior_actions=prior), explicit=True)


@router.post("/spaces/{space_id}/feedback/implicit")
async def submit_implicit_feedback(space_id: UUID, payload: ImplicitFeedbackIn, request: Request,
                                   tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner", "verifier"})
    context = await _context(request, tenant, space_id, payload.receipt_id)
    return await _process(request, tenant, space_id, context,
                          lambda engine, gate, prior: engine.process_implicit_signal(
                              payload.receipt_id, payload.signal_type, chosen_action=payload.chosen_action,
                              receipt=context, tenant_id=tenant, space_id=space_id, gate_status=gate), explicit=False)


@router.get("/spaces/{space_id}/expert/queue")
@router.get("/spaces/{space_id}/feedback/pending")
async def pending_reviews(space_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                          offset: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=100),
                          sort: QueueSort | None = None,
                          min_uncertainty: float | None = Query(None, ge=0, le=1, allow_inf_nan=False),
                          priority: Literal["recent", "uncertainty"] | None = None) -> dict[str, Any]:
    """Return pending reviews, highest issuance uncertainty first by default.

    Unmeasured receipts follow measured receipts in uncertainty order. An explicit
    minimum includes scores at the cutoff and excludes unmeasured receipts.
    The verification budget covers the latest 100 scores in the entire space.
    """
    legacy_recent = sort is None and priority == "recent"
    rows = await ranked_pending(request, tenant, space_id, offset=offset, limit=limit + 1, expert_panel=True,
                                sort=sort or ("newest" if legacy_recent else "uncertainty"),
                                minimum=min_uncertainty, include_act=priority != "uncertainty")
    from jm_hosted.entity_step_change import EntityStepChangeDetector
    detector = EntityStepChangeDetector()
    shifted = set()
    for eid in {r.entity_memory_id for r in rows[:limit] if r.entity_memory_id}:
        if (await detector.check_entity(eid, space_id, request.app.state.entity_memory)).shifted:
            shifted.add(eid)
    items = [dict(receipt_id=r.receipt_id, reference_id=r.reference_id, category=r.category,
                  entity_shifted=r.entity_memory_id in shifted,
                  entity_count=r.entity_count,
                  timestamp=r.scored_at, action=r.recommended_action, tier=r.tier, factors=r.factors,
                  uncertainty_score=r.uncertainty_score, confidence=r.confidence) for r in rows[:limit]]
    budget = await rolling_budget(request, tenant, space_id)
    result: dict[str, Any] = {"items": items, "has_more": len(rows) > limit,
                              "verification_rate": budget.rate, "verification_budget_met": budget.met}
    if budget.warning:
        result["budget_warning"] = budget.warning
    return result


@router.get("/spaces/{space_id}/feedback/stats", response_model=FeedbackStats, response_model_exclude_unset=True)
async def feedback_stats(space_id: UUID, request: Request,
                         tenant: str = Depends(tenant_id), mine: bool = False) -> FeedbackStats:
    if mine:
        require_role(request, {"owner", "verifier"})
        return FeedbackStats(expert=await reviews.impact(request, tenant, space_id))
    if request.app.state.store is None:
        _space_config(request, tenant, space_id)
        return _engine(request).stats(tenant, space_id)
    if await request.app.state.store.space(tenant, str(space_id)) is None:
        raise HTTPException(404, "Space not found")
    events = feedback_events.c
    async with request.app.state.store.sessions() as session:
        total, explicit, accepted, applied, last = (await session.execute(select(
            func.count(), func.count(case((events.feedback_type == "explicit_correction", 1))),
            func.count(case((events.feedback_type == "implicit_accept", 1))),
            func.count(case((events.applied.is_(True), 1))), func.max(events.created_at)
        ).where(events.tenant_id == tenant, events.space_id == str(space_id)))).one()
    return FeedbackStats(total_events=total, explicit_count=explicit, implicit_count=total - explicit, implicit_accepted=accepted,
                         preference_updates_applied=applied, last_feedback_at=reviews.utc(last) if last else None)


@router.get("/spaces/{space_id}/feedback/history")
async def feedback_history(space_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                           limit: int = Query(50, ge=1, le=100), mine: bool = False,
                           offset: int = Query(0, ge=0)) -> dict[str, Any]:
    require_role(request, {"owner", "verifier"})
    if mine:
        return await reviews.history(request, tenant, space_id, offset, limit)
    store = request.app.state.store
    if store is None:
        _space_config(request, tenant, space_id)
        return {"items": _engine(request).history(tenant, space_id, limit, offset)}
    if await store.space(tenant, str(space_id)) is None:
        raise HTTPException(404, "Space not found")
    c = feedback_events.c
    async with store.sessions() as session:
        rows = (await session.execute(select(c.id.label("event_id"), c.receipt_id, c.feedback_type,
            c.preferred_action, c.rejected_action, c.created_at, c.applied, c.context).where(
            c.tenant_id == tenant, c.space_id == str(space_id)).order_by(
            c.created_at.desc(), c.id.desc()).offset(offset).limit(limit))).mappings()
        items = []
        for row in rows:
            item = dict(row)
            item["created_at"] = reviews.utc(item["created_at"])
            sealed = item.pop("context")
            if item["applied"] and item["feedback_type"] == "explicit_correction":
                context = open_sealed(sealed, tenant, f"feedback.context:{item['event_id']}")
                item.update(FeedbackEngine.impact(context))
            items.append(item)
        return {"items": items}


@router.put("/spaces/{space_id}/feedback/config", response_model=FeedbackConfig)
async def update_feedback_config(space_id: UUID, payload: FeedbackConfigPatch, request: Request,
                                 tenant: str = Depends(tenant_id)) -> FeedbackConfig:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        _space_config(request, tenant, space_id)
        values = _engine(request).config(tenant, space_id).model_dump()
        values.update(payload.model_dump(exclude_none=True))
        config = FeedbackConfig.model_validate(values)
    else:
        config = await _save_db_config(request, tenant, space_id, payload)
    _engine(request).set_config(tenant, space_id, config)
    return config


async def apply_queued_feedback(request: Request, tenant: str, space_id: UUID) -> int:
    """Apply queued signals after verify has committed its gate update."""
    engine = _engine(request)
    if request.app.state.store is None:
        decisions = [item for item in request.app.state.decisions.values()
                     if item.tenant == tenant and item.space_id == space_id]
        categories = {item.category for item in decisions}
        applied = 0
        for category in categories:
            context = next((item for item in engine._events.get((tenant, space_id), [])
                             if item.context.category == category), None)
            if context is not None:
                applied += engine.batch_apply_queued(tenant_id=tenant, space_id=space_id,
                                                     gate_status=await _gate_status(request, context.context),
                                                     category=category)
        return applied
    return await _apply_db_feedback(request, tenant, space_id)


async def _apply_db_feedback(request: Any, tenant: str, space_id: UUID, *, replay: bool = False) -> int:
    """Drain durable preferences under the same space lock as scoring."""
    store = request.app.state.store
    settings = request.app.state.settings
    applied = 0
    async with store.space_write(tenant) as session:
        space_row = (await session.execute(select(spaces).where(
            spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None))
            .with_for_update(key_share=True))).mappings().first()
        if space_row is None:
            # A space can be deleted between replay's inventory and this transaction.
            if replay:
                return 0
            raise HTTPException(404, "Space not found")
        config = SpaceCreate.model_validate(space_row["config"])
        feedback_row = (await session.execute(select(feedback_config).where(
            feedback_config.c.tenant_id == tenant, feedback_config.c.space_id == str(space_id)))).mappings().first()
        feedback_settings = FeedbackConfig.model_validate({key: feedback_row[key] for key in (
            "implicit_weight", "explicit_weight", "min_feedback_before_update", "enabled")}) \
            if feedback_row is not None else FeedbackConfig(enabled=True, min_feedback_before_update=1)
        if not feedback_settings.enabled:
            return 0
        scope = []
        if space_row["scorer_reset_at"] is not None:
            scope.append(feedback_events.c.receipt_id.in_(select(decisions.c.receipt_id).where(
                decisions.c.space_id == str(space_id), decisions.c.scored_at > space_row["scorer_reset_at"])))
        rows = list((await session.execute(select(feedback_events).where(*scope,
            feedback_events.c.tenant_id == tenant, feedback_events.c.space_id == str(space_id),
            feedback_events.c.applied.is_(False)).order_by(
                feedback_events.c.created_at, feedback_events.c.id).with_for_update())).mappings())
        decoded: list[tuple[Any, dict[str, Any], Any]] = []
        for row in rows:
            if feedback_row is None and row["feedback_type"] != "explicit_correction":
                continue
            try:
                context = open_sealed(row["context"], tenant, f"feedback.context:{row['id']}")
                disposition = context.get("dashboard_disposition")
                if disposition == "skip":
                    continue
                decision = (await session.execute(select(decisions).where(
                    decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                    decisions.c.receipt_id == str(row["receipt_id"]))))
                decision = decision.mappings().first()
                if decision is None:
                    continue
                decoded.append((row, context, decision))
            except (TypeError, ValueError, KeyError):
                continue
        counts: dict[str, int] = {}
        for _, context, _ in decoded:
            counts[str(context.get("category", ""))] = counts.get(str(context.get("category", "")), 0) + 1
        if not decoded:
            return 0
        scorer = flows._scorer(space_row, tenant, flows._checkpoint_secret(settings, space_row))
        revision = int(space_row["revision"])
        for row, context, decision in decoded:
            category = str(context.get("category") or decision["category"])
            if counts.get(category, 0) < feedback_settings.min_feedback_before_update:
                continue
            forced_closed = await flows._durable_gate_closure(session, request, tenant, space_id, category)
            window, finals, sources = await flows._gate_window(session, tenant, space_id, category)
            gate = category_gate(category, window, finals, sources, forced_closed=forced_closed,
                                 empty_basis="attested" if space_row["evidence_policy"] == "attested_only"
                                 else "reported")
            if gate.status != "OPEN":
                continue
            factors = tuple(float(value) for value in context.get("factors") or ())
            actions = tuple(str(value) for value in context.get("actions") or config.actions)
            if len(factors) != len(config.factors) or set(actions) != set(config.actions):
                continue
            event = FeedbackEvent(event_id=UUID(str(row["id"])), receipt_id=UUID(str(row["receipt_id"])),
                                  feedback_type=row["feedback_type"], preferred_action=row["preferred_action"],
                                  rejected_action=row["rejected_action"], weight=float(row["weight"]),
                                  context=context, created_at=row["created_at"])
            receipt = ReceiptContext(receipt_id=event.receipt_id, tenant_id=tenant, space_id=space_id,
                                     category=category, category_index=config.categories.index(category),
                                     scored_action=str(context.get("scored_action") or decision["action"]),
                                     factors=factors, actions=actions,
                                     ranked_actions=tuple(str(item["action"]) for item in decision["score_response"].get("ranked", [])))
            if not request.app.state.feedback_engine.apply_persisted_event(
                    event, receipt, scorer, config=feedback_settings):
                continue
            revision += 1
            state = capture(scorer, revision)
            state["key_version"] = settings.zdr_key_version
            updated_context = {**context, **FeedbackEngine.impact(event.context), "feedback_applied_at": datetime.now(timezone.utc).isoformat(),  # TIMING-SAFE: server-owned UTC timestamp
                               "feedback_applied_revision": revision}
            await session.execute(update(feedback_events).where(
                feedback_events.c.id == str(row["id"]), feedback_events.c.applied.is_(False)).values(
                    applied=True, score_delta=(updated_context["score_after"] - updated_context["score_before"]
                                               if "score_after" in updated_context else None),
                    context=seal(updated_context, tenant, f"feedback.context:{row['id']}")))
            await session.execute(update(spaces).where(
                spaces.c.tenant_id == tenant, spaces.c.id == str(space_id)).values(
                    revision=revision, tensor=tensor(scorer).flatten(order="C").tolist(), scorer_runtime=state,
                    checkpoint_mac=mac(state, tenant, str(space_id), flows._secret(settings, settings.zdr_key_version))))
            applied += 1
    return applied


async def replay_queued_feedback(app: Any) -> int:
    """Replay durable feedback once after a DB-backed process starts."""
    if app.state.store is None:
        return 0
    async with app.state.store.sessions() as session:
        events = feedback_events.c
        eligible = select(events.tenant_id, events.space_id).select_from(
            feedback_events.join(spaces, (events.space_id == spaces.c.id) &
                                 (events.tenant_id == spaces.c.tenant_id))
        ).where(events.applied.is_(False), spaces.c.deleted_at.is_(None)).distinct()
        scopes = (await session.execute(eligible)).all()
    request = type("StartupRequest", (), {"app": app})()
    total = 0
    for tenant, space_id in scopes:
        total += await _apply_db_feedback(request, str(tenant), UUID(str(space_id)), replay=True)
    return total
