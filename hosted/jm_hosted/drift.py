"""Low-cost rolling quality drift detection for DLJ label outcomes."""
from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class OutcomeRecord:
    outcome: float
    category: str
    entity_id: str | None = None


@dataclass(frozen=True)
class CategoryDrift:
    overall_accuracy: float
    baseline_accuracy: float
    accuracy_delta: float
    psi: float
    alert: bool

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass(frozen=True)
class EntityDrift(CategoryDrift):
    entity_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"entity_id": self.entity_id, **CategoryDrift.as_dict(self)}


@dataclass(frozen=True)
class DriftReport:
    overall_accuracy: float
    baseline_accuracy: float
    accuracy_delta: float
    psi: float
    alert: bool
    by_category: dict[str, CategoryDrift]
    by_entity: dict[str, EntityDrift]

    def as_dict(self) -> dict[str, Any]:
        return {"overall_accuracy": self.overall_accuracy, "baseline_accuracy": self.baseline_accuracy,
                "accuracy_delta": self.accuracy_delta, "psi": self.psi, "alert": self.alert,
                "by_category": {k: v.as_dict() for k, v in self.by_category.items()},
                "by_entity": {k: v.as_dict() for k, v in self.by_entity.items()}}


def _mean(rows: list[OutcomeRecord]) -> float:
    return sum(row.outcome for row in rows) / len(rows) if rows else 0.0


def _bins(rows: list[OutcomeRecord]) -> list[int]:
    counts = [0] * 10
    for row in rows:
        index = min(9, max(0, int(row.outcome * 10)))
        counts[index] += 1
    return counts


def population_stability_index(current: list[OutcomeRecord], baseline: list[OutcomeRecord]) -> float:
    """Compute PSI with Laplace smoothing, safe for empty or degenerate windows."""
    if not current or not baseline:
        return 0.0
    actual = _bins(current)
    expected = _bins(baseline)
    actual_total, expected_total = len(current) + 10, len(baseline) + 10
    value = 0.0
    for observed, prior in zip(actual, expected):
        actual_pct = (observed + 1) / actual_total
        expected_pct = (prior + 1) / expected_total
        value += (actual_pct - expected_pct) * math.log(actual_pct / expected_pct)
    return value


async def restore_from_store(store: Any, detectors: dict[tuple[str, Any], "DriftDetector"],
                             limit: int = 2099) -> None:
    """Rebuild recent in-memory windows from durable final observations."""
    from sqlalchemy import func, select
    from jm_hosted.db.models import decisions, observations

    rank = func.row_number().over(partition_by=(decisions.c.tenant_id, decisions.c.space_id),
                                  order_by=(observations.c.verified_at.desc(), observations.c.id.desc())).label("position")
    recent = (select(decisions.c.tenant_id, decisions.c.space_id, decisions.c.category,
                    decisions.c.entity_memory_id, observations.c.verdict, observations.c.response, rank)
             .join(observations, observations.c.receipt_id == decisions.c.receipt_id)
             .where(observations.c.verdict.in_(("CONFIRM", "OVERRIDE"))).subquery())
    query = select(recent).where(recent.c.position <= limit).order_by(
        recent.c.tenant_id, recent.c.space_id, recent.c.position.desc())
    async with store.sessions() as session:
        rows = (await session.stream(query.execution_options(yield_per=256))).mappings()
        async for row in rows:
            tenant = str(row["tenant_id"])
            space_id = UUID(str(row["space_id"]))
            key = (tenant, space_id)
            if key not in detectors:
                detectors[key] = DriftDetector()
            detector = detectors[key]
            quality = (row["response"] or {}).get("outcome_quality")
            detector.update(float(row["verdict"] == "CONFIRM") if quality is None else quality,
                            str(row["category"]), row["entity_memory_id"])


class DriftDetector:
    def __init__(self, window_size: int = 1000, psi_threshold: float = 0.25,
                 accuracy_drop_threshold: float = 0.05):
        if (not isinstance(window_size, int) or isinstance(window_size, bool) or window_size < 1
                or not math.isfinite(float(psi_threshold)) or psi_threshold < 0
                or not math.isfinite(float(accuracy_drop_threshold)) or accuracy_drop_threshold < 0):
            raise ValueError("drift thresholds and window_size must be non-negative")
        self.window_size = int(window_size)
        self.psi_threshold = float(psi_threshold)
        self.accuracy_drop_threshold = float(accuracy_drop_threshold)
        # 99 additional records let us reconstruct the preceding 99 checks on demand.
        self._records: deque[OutcomeRecord] = deque(maxlen=self.window_size * 2 + 99)

    def update(self, outcome: float, category: str, entity_id: str | None = None) -> None:
        value = float(outcome)
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError("outcome must be finite and between 0 and 1")
        if not category:
            raise ValueError("category must not be empty")
        self._records.append(OutcomeRecord(value, str(category), str(entity_id) if entity_id is not None else None))

    def get_window(self) -> list[OutcomeRecord]:
        return list(self._records)[-self.window_size:]

    def history(self, limit: int = 5) -> list[DriftReport]:
        if limit < 1:
            return []
        rows = list(self._records)
        return [self._report(rows[max(0, end - 2*self.window_size):end])
                for end in range(max(1, len(rows)-min(limit,100)+1), len(rows)+1)]

    def _drift(self, current: list[OutcomeRecord], baseline: list[OutcomeRecord]) -> CategoryDrift:
        current_mean, baseline_mean = _mean(current), _mean(baseline)
        # A group entering or leaving the window has no comparable pair of means.
        delta = current_mean - baseline_mean if current and baseline else 0.0
        psi = population_stability_index(current, baseline)
        return CategoryDrift(current_mean, baseline_mean, delta, psi,
                             delta < -self.accuracy_drop_threshold or psi > self.psi_threshold)

    def check(self) -> DriftReport:
        return self._report(list(self._records)[-2*self.window_size:])

    def _report(self, rows: list[OutcomeRecord]) -> DriftReport:
        current = rows[-self.window_size:]
        baseline = rows[:-self.window_size] or current
        overall = self._drift(current, baseline)
        def grouped(records: list[OutcomeRecord]) -> tuple[dict[str, list[OutcomeRecord]], dict[str, list[OutcomeRecord]]]:
            categories: dict[str, list[OutcomeRecord]] = defaultdict(list)
            entities: dict[str, list[OutcomeRecord]] = defaultdict(list)
            for record in records:
                categories[record.category].append(record)
                if record.entity_id is not None:
                    entities[record.entity_id].append(record)
            return categories, entities

        categories, entities = grouped(current)
        prior_categories, prior_entities = grouped(baseline)
        by_category = {name: self._drift(categories.get(name, []), prior_categories.get(name, []))
                       for name in sorted(categories.keys() | prior_categories.keys())}
        ranked: list[EntityDrift] = []
        for entity in entities.keys() | prior_entities.keys():
            drift = self._drift(entities.get(entity, []), prior_entities.get(entity, []))
            ranked.append(EntityDrift(**drift.__dict__, entity_id=entity or ""))
        ranked.sort(key=lambda item: (item.accuracy_delta, -item.psi, item.entity_id))
        return DriftReport(overall.overall_accuracy, overall.baseline_accuracy, overall.accuracy_delta,
                           overall.psi, overall.alert, by_category,
                           {item.entity_id: item for item in ranked[:10]})
