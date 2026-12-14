"""Bounded per-category drift detection and conservation-gate transitions."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Literal

CategoryState = Literal["OPEN", "CLOSED"]


@dataclass(frozen=True)
class GateSnapshot:
    category: str
    state: CategoryState
    decision_index: int
    verified: int
    accuracy: float | None
    threshold: float
    window: int
    reason: str


@dataclass(frozen=True)
class GateTransition:
    category: str
    state: CategoryState
    decision_index: int
    accuracy: float
    reason: str


class DriftEngine:
    """Track verified outcomes while keeping gate state category-local.

    The scorer reference is intentionally opaque. The engine records only the
    verified outcomes needed for drift detection and never mutates scorer state.
    """

    def __init__(
        self,
        scorer: Any | None = None,
        *,
        categories: tuple[str, ...] = (
            "maintenance",
            "repair",
            "recall",
            "warranty",
            "diagnostic",
            "tire_service",
        ),
        threshold: float = 0.75,
        window: int = 20,
        reopen_minimum: int = 20,
        regime_break_index: int = 200,
        flood_category: str = "recall",
        close_after: int | None = None,
    ) -> None:
        if not categories or len(set(categories)) != len(categories):
            raise ValueError("categories must be non-empty and unique")
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("threshold must be within [0, 1]")
        if window < 1 or reopen_minimum < 1:
            raise ValueError("window and reopen_minimum must be positive")
        if regime_break_index < 1:
            raise ValueError("regime_break_index must be positive")
        if close_after is not None and close_after < 1:
            raise ValueError("close_after must be positive")
        if flood_category not in categories:
            raise ValueError("flood_category must be a known category")
        self.scorer = scorer
        self.categories = categories
        self.threshold = threshold
        self.window = window
        self.reopen_minimum = reopen_minimum
        self.regime_break_index = regime_break_index
        self.flood_category = flood_category
        self.close_after = close_after
        self._outcomes: dict[str, deque[bool]] = {
            category: deque(maxlen=window) for category in categories
        }
        self._verified = dict.fromkeys(categories, 0)
        self._states: dict[str, CategoryState] = dict.fromkeys(categories, "OPEN")
        self._closed_at = dict.fromkeys(categories, None)
        self._transitions: list[GateTransition] = []
        self._last_decision = 0
        self._since_break = dict.fromkeys(categories, 0)
        self._recovery_support = dict.fromkeys(categories, 0)

    def prime(self, category: str, outcomes: list[bool], *, verified: int | None = None) -> None:
        """Seed a steady-state window without emitting a transition."""
        self._check_category(category)
        if not outcomes:
            raise ValueError("prime requires at least one outcome")
        if len(outcomes) > self.window:
            raise ValueError("prime outcomes cannot exceed the sliding window")
        self._outcomes[category].extend(outcomes)
        self._verified[category] = verified if verified is not None else len(outcomes)
        if self._verified[category] < len(outcomes):
            raise ValueError("verified cannot be below the primed window size")
        self._states[category] = "OPEN"
        self._closed_at[category] = None

    def record(self, decision_index: int, category: str, correct: bool) -> GateSnapshot:
        """Admit one verified outcome and evaluate only its category."""
        self._check_category(category)
        if decision_index <= self._last_decision:
            raise ValueError("decision_index must increase")
        self._last_decision = decision_index
        if decision_index >= self.regime_break_index and category == self.flood_category:
            self._since_break[category] += 1
        self._outcomes[category].append(bool(correct))
        self._verified[category] += 1
        if self._states[category] == "CLOSED" and correct:
            self._recovery_support[category] += 1
        accuracy = self._accuracy(category)
        if len(self._outcomes[category]) >= self.window and accuracy is not None:
            self._evaluate(category, decision_index, accuracy)
        return self.snapshot(category)

    def inject_regime_break(
        self,
        *,
        decision_index: int | None = None,
        category: str | None = None,
        outcomes: list[bool] | None = None,
    ) -> list[GateSnapshot]:
        """Record a bounded shifted-outcome batch for one category."""
        start = self.regime_break_index if decision_index is None else decision_index
        target = self.flood_category if category is None else category
        values = outcomes if outcomes is not None else [False] * 40
        return [
            self.record(start + offset, target, value)
            for offset, value in enumerate(values)
        ]

    def snapshot(self, category: str) -> GateSnapshot:
        self._check_category(category)
        return GateSnapshot(
            category=category,
            state=self._states[category],
            decision_index=self._last_decision,
            verified=self._verified[category],
            accuracy=self._accuracy(category),
            threshold=self.threshold,
            window=self.window,
            reason="open" if self._states[category] == "OPEN" else "drift_detected",
        )

    def checkpoint(self, decision_index: int | None = None) -> dict[str, GateSnapshot]:
        index = self._last_decision if decision_index is None else decision_index
        return {
            category: GateSnapshot(
                category=category,
                state=self._states[category],
                decision_index=index,
                verified=self._verified[category],
                accuracy=self._accuracy(category),
                threshold=self.threshold,
                window=self.window,
                reason="open" if self._states[category] == "OPEN" else "drift_detected",
            )
            for category in self.categories
        }

    @property
    def transitions(self) -> tuple[GateTransition, ...]:
        return tuple(self._transitions)

    def _evaluate(self, category: str, decision_index: int, accuracy: float) -> None:
        state = self._states[category]
        ready_to_close = self.close_after is None or self._since_break[category] >= self.close_after
        if state == "OPEN" and accuracy < self.threshold and ready_to_close:
            self._states[category] = "CLOSED"
            self._closed_at[category] = self._verified[category]
            self._recovery_support[category] = 0
            self._transitions.append(
                GateTransition(
                    category,
                    "CLOSED",
                    decision_index,
                    accuracy,
                    "below_threshold",
                )
            )
        elif (
            state == "CLOSED"
            and accuracy > self.threshold
            and self._recovery_support[category] >= self.reopen_minimum
        ):
            self._states[category] = "OPEN"
            self._closed_at[category] = None
            self._transitions.append(
                GateTransition(
                    category,
                    "OPEN",
                    decision_index,
                    accuracy,
                    "recovery_support",
                )
            )

    def _accuracy(self, category: str) -> float | None:
        values = self._outcomes[category]
        return sum(values) / len(values) if values else None

    def _check_category(self, category: str) -> None:
        if category not in self._outcomes:
            raise ValueError(f"Unknown category: {category}")
