"""Qualification guards for initial, periodic and post-regime operation."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid4


class QualificationEngine:
    def __init__(self, *, min_initial_decisions: int = 50, periodic_interval: int = 500,
                 post_regime_decisions: int = 20, theta_min: float = 0.70) -> None:
        self.min_initial_decisions = min_initial_decisions
        self.periodic_interval = periodic_interval
        self.post_regime_decisions = post_regime_decisions
        self.theta_min = theta_min
        self._records: dict[tuple[str, UUID], list[dict[str, Any]]] = {}
        self._verified: dict[tuple[str, UUID], dict[str, list[bool]]] = {}
        self._regime_counts: dict[tuple[str, UUID, UUID], int] = {}
        self._qualified: set[tuple[str, UUID]] = set()

    @staticmethod
    def _accuracy(values: Sequence[bool]) -> float:
        return sum(bool(value) for value in values) / len(values) if values else 0.0

    def record_verification(self, tenant_id: str, space_id: UUID, category: str, correct: bool,
                            *, regime_ids: Sequence[UUID] = ()) -> None:
        key = (tenant_id, space_id)
        self._verified.setdefault(key, {}).setdefault(category, []).append(bool(correct))
        for regime_id in regime_ids:
            regime_key = (tenant_id, space_id, regime_id)
            self._regime_counts[regime_key] = self._regime_counts.get(regime_key, 0) + 1

    def metrics(self, tenant_id: str, space_id: UUID) -> dict[str, dict[str, float | int]]:
        return {category: {"verified": len(values), "accuracy": self._accuracy(values)}
                for category, values in self._verified.get((tenant_id, space_id), {}).items()}

    def _record(self, tenant_id: str, space_id: UUID, qualification_type: str, status: str,
                metrics: Mapping[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        record = {"id": uuid4(), "tenant_id": tenant_id, "space_id": space_id,
                  "qualification_type": qualification_type, "started_at": now,
                  "completed_at": now if status != "running" else None, "status": status,
                  "metrics": dict(metrics)}
        self._records.setdefault((tenant_id, space_id), []).append(record)
        if qualification_type == "initial" and status == "passed":
            self._qualified.add((tenant_id, space_id))
        return record

    def initial_qualification(self, tenant_id: str, space_id: UUID, *, categories: Sequence[str] | None = None,
                              metrics: Mapping[str, Sequence[bool]] | None = None) -> dict[str, Any]:
        if metrics is not None:
            self._verified[(tenant_id, space_id)] = {name: [bool(v) for v in values]
                                                     for name, values in metrics.items()}
        values = self._verified.get((tenant_id, space_id), {})
        selected = list(categories or values.keys())
        summary = {name: {"verified": len(values.get(name, [])), "accuracy": self._accuracy(values.get(name, []))}
                   for name in selected}
        enough = bool(selected) and all(item["verified"] >= self.min_initial_decisions for item in summary.values())
        passed = enough and all(item["accuracy"] > self.theta_min for item in summary.values())
        return self._record(tenant_id, space_id, "initial", "passed" if passed else "failed", summary)

    def periodic_requalification(self, tenant_id: str, space_id: UUID, *, force: bool = False) -> dict[str, Any] | None:
        values = self._verified.get((tenant_id, space_id), {})
        total = sum(len(items) for items in values.values())
        if not force and (total == 0 or total % self.periodic_interval != 0):
            return None
        summary = self.metrics(tenant_id, space_id)
        passed = bool(summary) and all(item["accuracy"] > self.theta_min for item in summary.values())
        return self._record(tenant_id, space_id, "periodic", "passed" if passed else "failed", summary)

    def post_regime_qualification(self, tenant_id: str, space_id: UUID, regime_id: UUID,
                                  *, category: str, force: bool = False) -> dict[str, Any] | None:
        count = self._regime_counts.get((tenant_id, space_id, regime_id), 0)
        if not force and count < self.post_regime_decisions:
            return None
        values = self._verified.get((tenant_id, space_id), {}).get(category, [])
        recent = values[-self.post_regime_decisions:]
        summary: dict[str, dict[str, Any]] = {
            category: {"verified": len(recent), "accuracy": self._accuracy(recent), "regime_id": str(regime_id)}}
        passed = len(recent) >= self.post_regime_decisions and summary[category]["accuracy"] > self.theta_min
        record = self._record(tenant_id, space_id, "post_regime", "passed" if passed else "failed", summary)
        if passed:
            self._qualified.add((tenant_id, space_id))
        return record

    def status(self, tenant_id: str, space_id: UUID) -> dict[str, Any]:
        records = self._records.get((tenant_id, space_id), [])
        latest = records[-1] if records else None
        return {"qualified": (tenant_id, space_id) in self._qualified,
                "theta_min": self.theta_min, "min_initial_decisions": self.min_initial_decisions,
                "periodic_interval": self.periodic_interval, "post_regime_decisions": self.post_regime_decisions,
                "metrics": self.metrics(tenant_id, space_id), "latest": latest,
                "records": list(records)}

    def records(self, tenant_id: str, space_id: UUID) -> list[dict[str, Any]]:
        return list(self._records.get((tenant_id, space_id), ()))

    def gate_allowed(self, tenant_id: str, space_id: UUID) -> bool:
        """Leave legacy spaces unchanged until qualification is explicitly tracked."""
        records = self._records.get((tenant_id, space_id), [])
        return not records or (tenant_id, space_id) in self._qualified
