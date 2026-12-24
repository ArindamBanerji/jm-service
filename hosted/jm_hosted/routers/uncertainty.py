"""Rank pending verification work by the uncertainty recorded at issuance."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from heapq import nlargest
from math import ceil
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import JSON, Float, Numeric, case, cast, column, func, select

from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import access_plan, gate
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import decisions, observations
from jm_hosted.feedback import reviews
from jm_hosted.models import Score, Unit, Wire
from jm_hosted.scoring.oracle import Decision
from jm_hosted.scoring.uncertainty import PRECISION, uncertainty_score
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter(prefix="/spaces/{space_id}/verify")


QueueSort = Literal["uncertainty", "newest", "oldest"]
WINDOW_SIZE = 100
BUDGET_THRESHOLD = 0.05


class ReviewBudget(Wire):
    window_scored: int
    window_verified: int

    @property
    def rate(self) -> float:
        return self.window_verified / self.window_scored if self.window_scored else 0.0

    @property
    def met(self) -> bool:
        return self.rate >= BUDGET_THRESHOLD

    @property
    def warning(self) -> str | None:
        if self.met:
            return None
        return f"Verification rate {self.rate:.1%} is below the 5% threshold for uncertainty-based gains"


class QueueEntry(Wire):
    receipt_id: UUID
    reference_id: str
    category: str
    recommended_action: str
    uncertainty_score: Unit | None
    scored_at: datetime
    factors: dict[str, float]


class ReviewEntry(QueueEntry):
    entity_memory_id: str | None = None
    entity_count: int | None = None
    tier: str
    confidence: float


async def _entity_count(request: Request, space_id: UUID, entity_id: str | None) -> int | None:
    if entity_id is None:
        return None
    stats = await request.app.state.entity_memory.get_stats(space_id, entity_id)
    return stats.count if stats is not None else None


class VerificationStats(Wire):
    total_scored: int
    total_verified: int
    verification_rate: float
    verification_budget_met: bool
    window_scored: int
    window_verified: int
    high_uncertainty_verified: int
    high_uncertainty_corrections: int
    low_uncertainty_verified: int
    low_uncertainty_corrections: int
    correction_rate_ratio: float | None
    accuracy_lift_per_100: float | None
    budget_efficiency: Literal["2x", "1.5x", "1x", "insufficient data"]


def _score_expression(dialect: str) -> Any:
    """Use the JSON score on new receipts and their immutable ranked distances on old ones."""
    response = decisions.c.score_response
    ranked = response["ranked"]
    elements = func.jsonb_array_elements(ranked) if dialect == "postgresql" else func.json_each(ranked)
    entries = elements.table_valued(column("value", JSON))
    distance = entries.c.value["distance"].as_float()
    mean = func.avg(distance)
    legacy = select(case((mean == 0, 1.0), else_=func.min(distance) / func.nullif(mean, 0))).select_from(
        entries).correlate(decisions).scalar_subquery()
    rounded = cast(func.round(cast(legacy, Numeric), PRECISION), Float)
    return func.coalesce(response["uncertainty_score"].as_float(), rounded)


async def _config(request: Request, tenant: str, sid: UUID, category: str | None) -> Any:
    require_role(request, {"owner", "verifier"})
    cfg = await reviews.config(request, tenant, sid)
    if category is not None and category not in cfg["categories"]:
        raise HTTPException(422, "Unknown category")
    return cfg


def _memory_scores(request: Request, tenant: str, sid: UUID, category: str | None) -> Iterator[tuple[Score, Decision]]:
    state = request.app.state
    for (owner, space, _), saved in state.scores.items():
        if owner == tenant and space == sid:
            score = saved["response"]
            if category is None or score.category == category:
                yield score, state.decisions[score.receipt_id]


async def rolling_budget(request: Request, tenant: str, sid: UUID, category: str | None = None) -> ReviewBudget:
    """Final outcomes among the latest 100 issued receipts, before any queue filtering."""
    state = request.app.state
    if state.store is None:
        with state.write_lock:
            scoped = (d for d in state.decisions.values() if d.tenant == tenant and d.space_id == sid
                      and (category is None or d.category == category))
            latest = nlargest(WINDOW_SIZE, scoped, key=lambda d: (d.scored_at, d.receipt_id))
            return ReviewBudget(window_scored=len(latest), window_verified=sum(
                state.finals.get(d.receipt_id) in ("CONFIRM", "OVERRIDE") for d in latest))
    d, o = decisions.c, observations.c
    recent = select(d.receipt_id).where(d.tenant_id == tenant, d.space_id == str(sid))
    if category is not None:
        recent = recent.where(d.category == category)
    window = recent.order_by(d.scored_at.desc(), d.receipt_id.desc()).limit(WINDOW_SIZE).subquery()
    # The partial unique index permits at most one final observation per receipt.
    joined = window.outerjoin(observations, (window.c.receipt_id == o.receipt_id) & (o.verdict != "NO_LABEL"))
    async with state.store.sessions() as session:
        scored, verified = (await session.execute(select(func.count(), func.count(o.id)).select_from(joined))).one()
    return ReviewBudget(window_scored=scored, window_verified=verified)


async def ranked_pending(request: Request, tenant: str, sid: UUID, *, limit: int,
                         category: str | None = None, minimum: float | None = None,
                         offset: int = 0, expert_panel: bool = False,
                         sort: QueueSort = "uncertainty", include_act: bool = False) -> list[ReviewEntry]:
    if sort == "uncertainty" or minimum is not None:
        gate.require(access_plan(request), "verify")
    cfg = await _config(request, tenant, sid, category)
    state = request.app.state
    if state.store is None:
        with state.write_lock:
            corrected = state.feedback_engine.corrected_receipts(tenant, sid) if expert_panel else set()
            candidates = [(s, d, getattr(s, "uncertainty_score", None))
                          for s, d in _memory_scores(request, tenant, sid, category)
                          if (include_act or s.tier != "ACT")
                          and s.receipt_id not in state.finals and s.receipt_id not in corrected]
            if minimum is not None:
                candidates = [row for row in candidates if row[2] is not None and row[2] >= minimum]
            candidates.sort(key=lambda row: (row[1].scored_at, row[0].receipt_id), reverse=sort != "oldest")
            if sort == "uncertainty":
                candidates.sort(key=lambda row: row[2] if row[2] is not None else -1, reverse=True)
            return [ReviewEntry(receipt_id=s.receipt_id, reference_id=d.reference_id, category=s.category,
                                entity_memory_id=d.entity_memory_id,
                                entity_count=await _entity_count(request, sid, d.entity_memory_id),
                                recommended_action=s.action, uncertainty_score=value,
                                scored_at=d.scored_at, tier=s.tier, confidence=s.confidence,
                                factors={} if d.tenant_zdr else dict(zip(cfg["factors"], d.factors)))
                    for s, d, value in candidates[offset:offset + limit]]
    d, o = decisions.c, observations.c
    async with state.store.sessions() as session:
        value = d.score_response["uncertainty_score"].as_float().label("uncertainty")
        final = select(o.id).where(o.receipt_id == d.receipt_id, o.verdict != "NO_LABEL").exists()
        query = select(d.receipt_id, d.reference_id, d.category, d.action, d.scored_at, d.factors, d.entity_memory_id,
                       d.score_response["tier"].as_string().label("tier"),
                       d.score_response["confidence"].as_float().label("confidence"), value).where(
            d.tenant_id == tenant, d.space_id == str(sid), ~final)
        if not include_act:
            query = query.where(d.score_response["tier"].as_string() != "ACT")
        if category is not None:
            query = query.where(d.category == category)
        if minimum is not None:
            query = query.where(value >= minimum)
        if expert_panel:
            e = reviews.events.c
            query = query.where(~select(e.id).where(e.receipt_id == d.receipt_id, e.tenant_id == tenant,
                                e.space_id == str(sid), e.feedback_type == "explicit_correction").exists())
        if sort == "uncertainty":
            query = query.order_by(value.desc().nulls_last())
        order = (d.scored_at.asc(), d.receipt_id.asc()) if sort == "oldest" else (d.scored_at.desc(), d.receipt_id.desc())
        rows = await session.execute(query.order_by(*order).offset(offset).limit(limit))
        return [ReviewEntry(receipt_id=row.receipt_id, reference_id=row.reference_id, category=row.category,
                            entity_memory_id=row.entity_memory_id,
                            entity_count=await _entity_count(request, sid, row.entity_memory_id),
                            recommended_action=row.action, uncertainty_score=row.uncertainty,
                            scored_at=reviews.utc(row.scored_at), tier=row.tier, confidence=row.confidence,
                            factors=dict(zip(cfg["factors"], receipt_factors(row.factors, tenant, str(row.receipt_id)) or [])))
                for row in rows]


@router.get("/queue", response_model=list[QueueEntry])
async def verification_queue(space_id: UUID, request: Request, response: Response, tenant: str = Depends(tenant_id),
                             limit: int = Query(10, ge=1, le=100), category: str | None = None,
                             sort: QueueSort = "uncertainty",
                             min_uncertainty: float | None = Query(None, ge=0, le=1, allow_inf_nan=False)) -> list[ReviewEntry]:
    """List non-ACT receipts awaiting a final outcome, highest issuance uncertainty first."""
    rows = await ranked_pending(request, tenant, space_id, category=category, limit=limit,
                                minimum=min_uncertainty, sort=sort)
    warning = (await rolling_budget(request, tenant, space_id)).warning
    if warning:
        response.headers["X-Verification-Budget-Warning"] = warning
    return rows


@dataclass
class Band:
    scored: int = 0
    verified: int = 0
    corrections: int = 0
    cold_hits: int = 0


async def _bands(request: Request, tenant: str, sid: UUID, category: str | None) -> tuple[Band, Band]:
    """Rank the entire scored population. Keep equal uncertainty in the same band."""
    high, low = Band(), Band()
    state = request.app.state
    if state.store is None:
        with state.write_lock:
            rows = [(s, decision, s.uncertainty_score if getattr(s, "uncertainty_score", None) is not None
                     else uncertainty_score(r.distance for r in s.ranked)) for s, decision in
                    _memory_scores(request, tenant, sid, category)]
            rows.sort(key=lambda row: row[2], reverse=True)
            if not rows:
                return high, low
            threshold = rows[ceil(len(rows) / 4) - 1][2]
            resolved = {receipt: record["response"].resolved_action
                        for (receipt, _), record in state.observations.items()
                        if record["response"].verdict != "NO_LABEL"}
            for s, decision, value_at_issue in rows:
                band = high if value_at_issue >= threshold else low
                band.scored += 1
                verdict = state.finals.get(s.receipt_id)
                if verdict is not None:
                    band.verified += 1
                    band.corrections += verdict == "OVERRIDE"
                    # A final can override into any action in a multi-action space.
                    band.cold_hits += resolved[s.receipt_id] == decision.cold_action
        return high, low
    d, o = decisions.c, observations.c
    async with state.store.sessions() as session:
        value = _score_expression(session.get_bind().dialect.name)
        joined = decisions.outerjoin(observations, (d.receipt_id == o.receipt_id) & (o.verdict != "NO_LABEL"))
        population = select(func.rank().over(order_by=value.desc()).label("position"),
                            func.count().over().label("size"), o.verdict, o.resolved_action, d.cold_action
                            ).select_from(joined).where(d.tenant_id == tenant, d.space_id == str(sid))
        if category is not None:
            population = population.where(d.category == category)
        p = population.subquery().c
        upper = ((p.position - 1) * 4 < p.size).label("upper_band")
        totals = select(upper, func.count(), func.count(p.verdict), func.count(case((p.verdict == "OVERRIDE", 1))),
                        func.count(case((p.cold_action == p.resolved_action, 1)))).group_by(upper)
        for upper_band, scored, verified, overrides, cold_hits in await session.execute(totals):
            band = high if upper_band else low
            band.scored, band.verified, band.corrections, band.cold_hits = scored, verified, overrides, cold_hits
    return high, low


@router.get("/stats", response_model=VerificationStats)
async def verification_stats(space_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                             category: str | None = None) -> VerificationStats:
    """Compare final-outcome coverage and correction yield for this space or category.

    The high band contains the most uncertain quarter of all scored receipts, including
    ties at the cutoff. Corrections are verified overrides. The ratio compares high to
    remaining receipts. Budget efficiency estimates correction yield against uniform
    sampling using the two observed rates and their population sizes. Accuracy lift
    counts extra correct live recommendations per 100 verified outcomes relative to
    the cold scorer on those same receipts. Verification rate uses the latest 100 receipts
    in scope (zero for an empty window). Band counts and lift are lifetime measurements.
    """
    await _config(request, tenant, space_id, category)
    high, low = await _bands(request, tenant, space_id, category)
    scored = high.scored + low.scored
    verified = high.verified + low.verified
    live_hits = verified - high.corrections - low.corrections
    ratio = None
    efficiency: Literal["2x", "1.5x", "1x", "insufficient data"] = "insufficient data"
    if high.verified and low.verified and low.corrections:
        high_rate = high.corrections / high.verified
        low_rate = low.corrections / low.verified
        ratio = high_rate / low_rate
        # Estimated corrections found vs uniform sampling of this same scored population.
        uniform_rate = (high_rate * high.scored + low_rate * low.scored) / scored
        gain = high_rate / uniform_rate
        efficiency = "2x" if gain >= 2 else "1.5x" if gain >= 1.5 else "1x"
    budget = await rolling_budget(request, tenant, space_id, category)
    return VerificationStats(total_scored=scored, total_verified=verified,
        verification_rate=budget.rate, verification_budget_met=budget.met,
        window_scored=budget.window_scored, window_verified=budget.window_verified,
        high_uncertainty_verified=high.verified, high_uncertainty_corrections=high.corrections,
        low_uncertainty_verified=low.verified, low_uncertainty_corrections=low.corrections,
        correction_rate_ratio=ratio, budget_efficiency=efficiency,
        accuracy_lift_per_100=100 * (live_hits - high.cold_hits - low.cold_hits) / verified if verified else None)
