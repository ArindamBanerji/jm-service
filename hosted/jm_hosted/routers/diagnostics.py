"""Recommend scorer geometry from verified, retained factor vectors."""
from __future__ import annotations

from fractions import Fraction
from math import ceil
from typing import Literal
from uuid import UUID

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, select

from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions, observations
from jm_hosted.models import ScorerType, SpaceCreate, Wire
from jm_hosted.routers.transfer import lookup, snapshot
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter(tags=["Scorer diagnostics"])


class CategoryDiagnostics(Wire):
    name: str
    decision_count: int
    verified_count: int
    within_variance: float | None
    between_variance: float | None
    estimated_patterns: int | None
    recommendation: ScorerType


class Diagnostics(Wire):
    scorer_type: ScorerType
    prototypes_per_category: int
    categories: list[CategoryDiagnostics]
    overall_recommendation: ScorerType
    suggested_prototypes: int
    confidence: Literal["high", "low", "insufficient_data"]


class Moments:
    """Online population variance. Counts also include receipts without retained factors."""

    def __init__(self, dimensions: int) -> None:
        self.issued = self.verified = self.samples = 0
        self.center = np.zeros(dimensions)
        self.squared_deviation = 0.0

    def observe(self, verified: bool, factors: list[float] | tuple[float, ...] | None) -> None:
        self.issued += 1
        self.verified += int(verified)
        if not verified or factors is None or len(factors) != self.center.size:
            return
        self.samples += 1
        delta = factors - self.center
        self.center += delta / self.samples
        self.squared_deviation += float(np.dot(delta, factors - self.center))


def summarize(config: SpaceCreate, moments: dict[str, Moments]) -> Diagnostics:
    centers = [m.center for m in moments.values() if m.samples]
    between = float(np.var(centers, axis=0).mean()) if len(centers) >= 2 else None
    categories = []
    for name, m in moments.items():
        within = max(0., m.squared_deviation / (m.samples * m.center.size)) if m.samples else None
        patterns = None
        if m.samples >= 20 and within is not None and between is not None:
            if between > 0:
                patterns = ceil(Fraction(within) / Fraction(between))
            elif within == 0:
                patterns = 1
            # Positive spread divided by zero has no finite pattern estimate.
        categories.append(CategoryDiagnostics(name=name, decision_count=m.issued, verified_count=m.verified,
            within_variance=within, between_variance=between, estimated_patterns=patterns,
            recommendation="glvq" if patterns is not None and patterns >= 3 else "profile"))
    largest = max((c.estimated_patterns or 0 for c in categories), default=0)
    minimum = min(m.samples for m in moments.values())
    return Diagnostics(scorer_type=config.scorer_type, prototypes_per_category=config.prototypes_per_category,
        categories=categories, overall_recommendation="glvq" if largest >= 3 else "profile",
        suggested_prototypes=max(2, min(8, largest)),
        confidence="high" if minimum >= 50 else "low" if minimum >= 20 else "insufficient_data")


@router.get("/spaces/{space_id}/scorer/diagnostics", response_model=Diagnostics)
async def diagnostics(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> Diagnostics:
    # Lifetime observations are descriptive. They grant no gate credit after a switch.
    async with snapshot(request) as session:
        space = await lookup(session, request, tenant, space_id)
        if space is None:
            raise HTTPException(404, "Space not found")
        config = space.config
        moments = {name: Moments(len(config.factors)) for name in config.categories}
        if session is None:
            state = request.app.state
            for decision in state.decisions.values():
                if decision.tenant == tenant and decision.space_id == space_id:
                    moments[decision.category].observe(decision.receipt_id in state.finals,
                        None if decision.tenant_zdr else decision.factors)
        else:
            d, o = decisions.c, observations.c
            query = select(d.category, d.receipt_id, d.factors, o.verdict).select_from(
                decisions.outerjoin(observations, and_(o.receipt_id == d.receipt_id, o.verdict != "NO_LABEL"))
            ).where(d.tenant_id == tenant, d.space_id == str(space_id))
            stream = await session.stream(query.execution_options(yield_per=256))
            async for name, receipt, stored, verdict in stream:
                factors = receipt_factors(stored, tenant, str(receipt)) if verdict and stored is not None else None
                moments[name].observe(verdict is not None, factors)
        return summarize(config, moments)
