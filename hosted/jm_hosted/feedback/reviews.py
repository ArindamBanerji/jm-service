"""Expert reads scoped by space and, for personal history, the admitted credential."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Boolean, Float, String, case, column, func, select, table

from jm_hosted._typing import Request
from jm_hosted.db.models import decisions, json_type, observations, spaces, timestamp, uuid_type
from jm_hosted.feedback.engine import FeedbackEngine
from jm_hosted.safety.entity_keys import open_sealed
from jm_hosted.storage.entity_snapshot import receipt_factors

events = table("feedback_events", column("id", uuid_type), column("tenant_id", uuid_type),
    column("space_id", uuid_type), column("receipt_id", uuid_type), column("feedback_type", String),
    column("preferred_action", String), column("rejected_action", String), column("weight", Float),
    column("context", json_type), column("applied", Boolean), column("created_at", timestamp),
    column("reviewer_id", String), column("score_delta", Float))


def reviewer(request: Request, tenant: str) -> str:
    if request.app.state.store is None:
        return tenant  # One owner identity per development tenant.
    return str(request.state.key_id)


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def config(request: Request, tenant: str, sid: UUID) -> Any:
    store = request.app.state.store
    if store is None:
        space = request.app.state.spaces.get((tenant, sid))
        if space is not None:
            return space.config.model_dump()
    else:
        async with store.sessions() as session:
            cfg = await session.scalar(select(spaces.c.config).where(
                spaces.c.id == str(sid), spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None)))
        if cfg is not None:
            return cfg
    raise HTTPException(404, "Space not found")


async def pending(request: Request, tenant: str, sid: UUID, offset: int, limit: int) -> dict[str, Any]:
    cfg = await config(request, tenant, sid)
    state = request.app.state
    items = []
    if state.store is None:
        reviewed = state.feedback_engine.corrected_receipts(tenant, sid)
        scores = {s["response"].receipt_id: s["response"] for s in state.scores.values()}
        rows = sorted((d for d in state.decisions.values() if d.tenant == tenant and d.space_id == sid
                       and d.receipt_id not in state.finals and d.receipt_id not in reviewed),
                      key=lambda d: (d.scored_at, d.receipt_id), reverse=True)
        for d in rows[offset:offset + limit + 1]:
            score = scores[d.receipt_id]
            items.append(dict(receipt_id=d.receipt_id, reference_id=d.reference_id, category=d.category,
                              timestamp=d.scored_at, action=score.action, tier=score.tier,
                              confidence=max(x.probability for x in score.ranked),
                              factors={} if d.tenant_zdr else dict(zip(cfg["factors"], d.factors))))
    else:
        d, e, o = decisions.c, events.c, observations.c
        final = select(o.id).where(o.receipt_id == d.receipt_id, o.verdict != "NO_LABEL").exists()
        corrected = select(e.id).where(e.tenant_id == tenant, e.space_id == str(sid),
                         e.receipt_id == d.receipt_id, e.feedback_type == "explicit_correction").exists()
        query = select(d.receipt_id, d.reference_id, d.category, d.scored_at, d.score_response, d.factors).where(
            d.tenant_id == tenant, d.space_id == str(sid), ~final, ~corrected
        ).order_by(d.scored_at.desc(), d.receipt_id.desc()).offset(offset).limit(limit + 1)
        async with state.store.sessions() as session:
            for row in (await session.execute(query)).mappings():
                response = row["score_response"]
                factors = receipt_factors(row["factors"], tenant, str(row["receipt_id"])) or []
                items.append(dict(receipt_id=row["receipt_id"], reference_id=row["reference_id"],
                    category=row["category"], timestamp=utc(row["scored_at"]), action=response["action"],
                    tier=response["tier"], confidence=max(x["probability"] for x in response["ranked"]),
                    factors=dict(zip(cfg["factors"], factors))))
    return {"items": items[:limit], "has_more": len(items) > limit}


def personal_scope(tenant: str, sid: UUID, who: str) -> tuple[Any, ...]:
    e = events.c
    return (e.tenant_id == tenant, e.space_id == str(sid), e.reviewer_id == who,
            e.feedback_type == "explicit_correction")


async def history(request: Request, tenant: str, sid: UUID, offset: int, limit: int) -> dict[str, Any]:
    await config(request, tenant, sid)
    who = reviewer(request, tenant)
    state = request.app.state
    items = []
    if state.store is None:
        stored = state.feedback_engine.personal(tenant, sid, who)
        for record in reversed(stored):
            d = state.decisions.get(record.event.receipt_id)
            if d is None:
                continue
            ctx = record.event.context or {}
            items.append(dict(event_id=record.event.event_id, receipt_id=d.receipt_id, reference_id=d.reference_id,
                              category=d.category, original_action=d.recommended_action,
                              preferred_action=record.event.preferred_action, created_at=record.event.created_at,
                              applied=record.applied, reason=ctx.get("reason"), **FeedbackEngine.impact(ctx)))
        items = items[offset:offset + limit + 1]
    else:
        e, d = events.c, decisions.c
        query = select(e.id, e.receipt_id, e.created_at, e.preferred_action, e.applied, e.context,
                       d.reference_id, d.category, d.action).select_from(events.join(decisions,
                       e.receipt_id == d.receipt_id)).where(*personal_scope(tenant, sid, who),
                       d.tenant_id == tenant, d.space_id == str(sid)).order_by(
                       e.created_at.desc(), e.id.desc()).limit(limit + 1).offset(offset)
        async with state.store.sessions() as session:
            for row in (await session.execute(query)).mappings():
                ctx = open_sealed(row["context"], tenant, f"feedback.context:{row['id']}")
                items.append(dict(event_id=row["id"], receipt_id=row["receipt_id"], reference_id=row["reference_id"],
                                  category=row["category"], original_action=row["action"], preferred_action=row["preferred_action"],
                                  created_at=utc(row["created_at"]), applied=row["applied"], reason=ctx.get("reason"),
                                  **FeedbackEngine.impact(ctx)))
    return {"items": items[:limit], "has_more": len(items) > limit}


async def impact(request: Request, tenant: str, sid: UUID) -> dict[str, Any]:
    await config(request, tenant, sid)
    who = reviewer(request, tenant)
    total = changed = 0
    categories: set[str] = set()
    sums: Counter[str] = Counter()
    samples: Counter[str] = Counter()
    if request.app.state.store is None:
        for record in request.app.state.feedback_engine.personal(tenant, sid, who):
            total += 1
            ctx = record.event.context or {}
            if record.applied and "score_after" in ctx and "score_before" in ctx:
                delta = ctx["score_after"] - ctx["score_before"]
                samples[record.event.preferred_action] += 1
                sums[record.event.preferred_action] += delta
                if abs(delta) > 1e-12:
                    changed += 1
                    categories.add(record.context.category)
    else:
        e, d = events.c, decisions.c
        query = select(e.preferred_action, d.category, func.count(), func.count(e.score_delta),
                       func.sum(e.score_delta), func.count(case((func.abs(e.score_delta) > 1e-12, 1)))
                       ).select_from(events.join(decisions, e.receipt_id == d.receipt_id)).where(
                       *personal_scope(tenant, sid, who), d.tenant_id == tenant, d.space_id == str(sid)
                       ).group_by(e.preferred_action, d.category)
        async with request.app.state.store.sessions() as session:
            for action, category, count, measured, shift, moves in await session.execute(query):
                total += count
                changed += moves
                if moves:
                    categories.add(category)
                samples[action] += measured
                sums[action] += shift or 0
    return dict(submitted=total, changed=changed, categories_influenced=len(categories),
                shifts={a: sums[a] / n for a, n in samples.items() if n})
