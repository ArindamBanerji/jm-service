"""Tenant- and space-scoped expert feedback routes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from sqlalchemy import Boolean, Float, Integer, String, case, column, func, insert, select, table, update

from jm_hosted.db.models import uuid_type, json_type, timestamp
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.feedback.contracts import FeedbackConfig, FeedbackStats
from jm_hosted.feedback.engine import (FeedbackDisabledError, FeedbackEngine, ReceiptContext)
from jm_hosted.models import SpaceCreate, Wire
from jm_hosted.scoring.gate import category_gate

from jm_hosted.safety.entity_keys import seal
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter()

_feedback_config_meta = table(
    "feedback_config", column("tenant_id", uuid_type), column("space_id", uuid_type),
    column("implicit_weight", Float), column("explicit_weight", Float),
    column("min_feedback_before_update", Integer), column("enabled", Boolean),
    column("updated_at", timestamp))
_feedback_events_meta = table(
    "feedback_events", column("id", uuid_type), column("tenant_id", uuid_type), column("space_id", uuid_type),
    column("receipt_id", uuid_type), column("feedback_type", String), column("preferred_action", String),
    column("rejected_action", String), column("weight", Float), column("context", json_type),
    column("applied", Boolean), column("created_at", timestamp))
feedback_config = _feedback_config_meta
feedback_events = _feedback_events_meta


class ExplicitFeedbackIn(Wire):
    receipt_id: UUID
    correct_action: str = Field(min_length=1, max_length=128)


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
    return request.app.state.feedback_engine


def _space_config(request: Request, tenant: str, space_id: UUID) -> Any:
    space = request.app.state.spaces.get((tenant, space_id))
    if space is None:
        raise HTTPException(404, "Space not found")
    return space


def _memory_context(request: Request, tenant: str, space_id: UUID, receipt_id: UUID) -> ReceiptContext:
    decision = request.app.state.decisions.get(receipt_id)
    if decision is None or decision.tenant != tenant or decision.space_id != space_id:
        raise HTTPException(404, "Receipt not found")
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
    decisions = [item for item in request.app.state.decisions.values()
                 if item.tenant == context.tenant_id and item.space_id == context.space_id]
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
    view = await __import__("jm_hosted.storage.flows", fromlist=["gate"]).gate(
        request.app.state.store, context.tenant_id, context.space_id)
    return next((item.status for item in view.categories if item.category == context.category), "CLOSED")


async def _db_config(request: Request, tenant: str, space_id: UUID) -> FeedbackConfig:
    async with request.app.state.store.sessions() as session:
        result = (await session.execute(select(feedback_config).where(
            feedback_config.c.tenant_id == tenant, feedback_config.c.space_id == str(space_id)))).mappings().first()
    config = (FeedbackConfig.model_validate({key: result[key] for key in (
        "implicit_weight", "explicit_weight", "min_feedback_before_update", "enabled")})
              if result is not None else FeedbackConfig())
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
                updated_at=datetime.now(timezone.utc), **config.model_dump()))
    return config


async def _persist_db_event(request: Request, tenant: str, space_id: UUID, context: ReceiptContext,
                            event_id: UUID, result: dict[str, Any]) -> None:
    event = request.app.state.feedback_engine.event(tenant, space_id, event_id)
    if event is None:
        return
    async with request.app.state.store.sessions.begin() as session:
        await session.execute(insert(feedback_events).values(
            id=str(event_id), tenant_id=tenant, space_id=str(space_id), receipt_id=str(context.receipt_id),
            feedback_type=event.feedback_type, preferred_action=event.preferred_action,
            rejected_action=event.rejected_action, weight=event.weight,
            context=seal(event.context or {}, tenant, f"feedback.context:{event_id}"), applied=bool(result.get("applied")),
            created_at=event.created_at or datetime.now(timezone.utc)))


async def _process(request: Request, tenant: str, space_id: UUID, context: ReceiptContext,
                   operation: Any) -> dict[str, Any]:
    engine = _engine(request)
    config = engine.config(tenant, space_id)
    if request.app.state.store is not None:
        config = await _db_config(request, tenant, space_id)
        engine.set_config(tenant, space_id, config)
    gate = await _gate_status(request, context)
    if request.app.state.store is None:
        scorer = request.app.state.scorers.get((tenant, space_id))
        if scorer is not None:
            engine.register_scorer(tenant, space_id, scorer)
    try:
        result = operation(gate)
    except FeedbackDisabledError as exc:
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if request.app.state.store is not None:
        await _persist_db_event(request, tenant, space_id, context, result["event_id"], result)
    return result


@router.post("/spaces/{space_id}/feedback")
async def submit_feedback(space_id: UUID, payload: ExplicitFeedbackIn, request: Request,
                          tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner", "verifier"})
    context = await _context(request, tenant, space_id, payload.receipt_id)
    return await _process(request, tenant, space_id, context,
                          lambda gate: _engine(request).process_explicit_correction(
                              payload.receipt_id, payload.correct_action, receipt=context,
                              tenant_id=tenant, space_id=space_id, gate_status=gate))


@router.post("/spaces/{space_id}/feedback/implicit")
async def submit_implicit_feedback(space_id: UUID, payload: ImplicitFeedbackIn, request: Request,
                                   tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner", "verifier"})
    context = await _context(request, tenant, space_id, payload.receipt_id)
    return await _process(request, tenant, space_id, context,
                          lambda gate: _engine(request).process_implicit_signal(
                              payload.receipt_id, payload.signal_type, chosen_action=payload.chosen_action,
                              receipt=context, tenant_id=tenant, space_id=space_id, gate_status=gate))


@router.get("/spaces/{space_id}/feedback/stats", response_model=FeedbackStats)
async def feedback_stats(space_id: UUID, request: Request,
                         tenant: str = Depends(tenant_id)) -> FeedbackStats:
    if request.app.state.store is None:
        _space_config(request, tenant, space_id)
        return _engine(request).stats(tenant, space_id)
    if await request.app.state.store.space(tenant, str(space_id)) is None:
        raise HTTPException(404, "Space not found")
    events = feedback_events.c
    async with request.app.state.store.sessions() as session:
        total, explicit, applied, last = (await session.execute(select(
            func.count(), func.count(case((events.feedback_type == "explicit_correction", 1))),
            func.count(case((events.applied.is_(True), 1))), func.max(events.created_at)
        ).where(events.tenant_id == tenant, events.space_id == str(space_id)))).one()
    return FeedbackStats(total_events=total, explicit_count=explicit, implicit_count=total - explicit,
                         preference_updates_applied=applied, last_feedback_at=last)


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
    return 0
