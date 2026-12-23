"""Compare the two most recent non-overlapping verified quality windows."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from statistics import fmean, pstdev
from typing import TYPE_CHECKING
from uuid import UUID

from jm_hosted.drift import OutcomeRecord, population_stability_index

if TYPE_CHECKING:
    from jm_hosted.entity_memory import EntityMemoryStore

HISTORY_LIMIT = 100


@dataclass(frozen=True)
class StepChangeResult:
    entity_id: str
    shifted: bool
    psi: float
    old_mean: float
    new_mean: float
    delta_sigma: float
    recommendation: str


class EntityStepChangeDetector:
    def __init__(self, window_size: int = 50, psi_threshold: float = 0.25,
                 mean_shift_sigma: float = 2.0):
        if type(window_size) is not int or not 1 <= window_size <= HISTORY_LIMIT // 2:
            raise ValueError("window size exceeds retained history")
        if any(not isfinite(v) or v <= 0 for v in (psi_threshold, mean_shift_sigma)):
            raise ValueError("thresholds must be positive and finite")
        self.window_size = window_size
        self.psi_threshold = psi_threshold
        self.mean_shift_sigma = mean_shift_sigma

    def evaluate(self, entity_id: str, history: list[float]) -> StepChangeResult:
        size = self.window_size
        new = history[-size:]
        old = history[-2 * size:-size]
        if any(not isfinite(q) or not 0 <= q <= 1 for q in old + new):
            raise ValueError("quality must be finite and between 0 and 1")
        before = fmean(old) if old else 0.0
        after = fmean(new) if new else 0.0
        psi = sigma = 0.0
        shifted = False
        if len(old) == size:
            # A zero-variance baseline still needs a finite, JSON-safe score.
            sigma = abs(after - before) / max(pstdev(old), 1e-9)
            psi = population_stability_index([OutcomeRecord(x, "") for x in new],
                                             [OutcomeRecord(x, "") for x in old])
            shifted = psi > self.psi_threshold or sigma > self.mean_shift_sigma
        recommendation = "stable"
        if shifted:
            recommendation = "reset_recommended"
        elif len(old) < size or psi > 0.10:
            recommendation = "monitoring"
        return StepChangeResult(entity_id, shifted, psi, before, after, sigma, recommendation)

    async def check_entity(self, entity_id: str, space_id: UUID | str,
                           store: EntityMemoryStore) -> StepChangeResult:
        stats = await store.get_stats(space_id, entity_id)
        return self.evaluate(entity_id, stats.qualities if stats else [])

    async def scan_all(self, space_id: UUID | str, store: EntityMemoryStore,
                       limit: int | None = 100) -> list[StepChangeResult]:
        rows = await store.list_entities(space_id, limit)
        alerts = [self.evaluate(row.entity_id, row.qualities) for row in rows]
        return sorted((a for a in alerts if a.shifted), key=lambda a: -a.delta_sigma)
