"""Serializable result contracts for read-only policy trials."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class CategoryComparison:
    category: str
    original_accuracy: float
    override_accuracy: float
    delta: float
    decisions_with_outcomes: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "original_accuracy": self.original_accuracy,
            "override_accuracy": self.override_accuracy,
            "delta": self.delta,
            "decisions_with_outcomes": self.decisions_with_outcomes,
        }


@dataclass(frozen=True)
class ChangedDecision:
    decision_id: UUID
    category: str
    original_action: str
    override_action: str
    actual_outcome: str | None
    original_correct: bool | None
    override_correct: bool | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_id": str(self.decision_id),
            "category": self.category,
            "original_action": self.original_action,
            "override_action": self.override_action,
            "actual_outcome": self.actual_outcome,
            "original_correct": self.original_correct,
            "override_correct": self.override_correct,
        }


@dataclass(frozen=True)
class CounterfactualResult:
    policy_original: dict[str, Any]
    policy_override: dict[str, Any]
    window_size: int
    decisions_replayed: int
    decisions_with_outcomes: int
    recommendations_changed: int
    accuracy_original: float
    accuracy_override: float
    accuracy_delta_pp: float
    costly_misses_prevented: int = 0
    costly_misses_introduced: int = 0
    per_category_comparison: list[CategoryComparison] = field(default_factory=list)
    changed_decisions: list[ChangedDecision] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "simulation_basis": "Current scorer checkpoint, with verified outcomes treated as available at replay time",
            "policy_original": dict(self.policy_original),
            "policy_override": dict(self.policy_override),
            "window_size": self.window_size,
            "decisions_replayed": self.decisions_replayed,
            "decisions_with_outcomes": self.decisions_with_outcomes,
            "recommendations_changed": self.recommendations_changed,
            "accuracy_original": self.accuracy_original,
            "accuracy_override": self.accuracy_override,
            "accuracy_delta_pp": self.accuracy_delta_pp,
            "costly_misses_prevented": self.costly_misses_prevented,
            "costly_misses_introduced": self.costly_misses_introduced,
            "per_category_comparison": [item.as_dict() for item in self.per_category_comparison],
            "changed_decisions": [item.as_dict() for item in self.changed_decisions],
        }


__all__ = ["CategoryComparison", "ChangedDecision", "CounterfactualResult"]
