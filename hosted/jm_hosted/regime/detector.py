"""Small, dependency-free distribution and accuracy shift detector.

The detector is deliberately advisory.  It emits scoped events; the caller is
responsible for closing the conservation gate and for qualification before
reopening it.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, lgamma, log
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID, uuid4


@dataclass(frozen=True)
class DecisionObservation:
    correct: bool
    action: str
    factors: tuple[float, ...]
    at: datetime


def _chi_square_p_value(statistic: float, degrees_of_freedom: int) -> float:
    """Return the chi-square upper tail without requiring scipy."""
    if statistic <= 0 or degrees_of_freedom <= 0:
        return 1.0
    a, x = degrees_of_freedom / 2.0, statistic / 2.0
    if x < a + 1.0:
        term, total = 1.0 / a, 1.0 / a
        for n in range(1, 200):
            term *= x / (a + n)
            total += term
            if abs(term) < abs(total) * 1e-12:
                break
        lower = total * exp(-x + a * log(x) - lgamma(a))
        return max(0.0, min(1.0, 1.0 - lower))
    term, total = 1.0, 1.0
    for n in range(1, 200):
        term *= (a - n) / x
        total += term
        if abs(term) < abs(total) * 1e-12:
            break
    upper = exp(-x + a * log(x) - lgamma(a)) * total / x
    return max(0.0, min(1.0, upper))


def _distribution(values: Iterable[str], support: Iterable[str] = ()) -> dict[str, float]:
    counts = Counter(values)
    keys = set(counts) | set(support)
    total = sum(counts.values())
    if not keys:
        return {}
    denominator = total + len(keys)
    return {key: (counts.get(key, 0) + 1) / denominator for key in sorted(keys)}


def _kl_divergence(current: Mapping[str, float], baseline: Mapping[str, float]) -> float:
    keys = set(current) | set(baseline)
    if not keys:
        return 0.0
    epsilon = 1e-12
    return sum(max(current.get(key, epsilon), epsilon) * log(
        max(current.get(key, epsilon), epsilon) / max(baseline.get(key, epsilon), epsilon))
        for key in keys)


class RegimeDetector:
    """Track bounded per-category observations and emit regime events."""

    def __init__(self, *, accuracy_window: int = 100, accuracy_drop: float = 0.05,
                 action_p_value: float = 0.01, feature_kl_threshold: float = 0.25) -> None:
        self.accuracy_window = max(2, accuracy_window)
        self.accuracy_drop = accuracy_drop
        self.action_p_value = action_p_value
        self.feature_kl_threshold = feature_kl_threshold
        self._observations: dict[tuple[str, UUID, str], list[DecisionObservation]] = defaultdict(list)
        self._action_baselines: dict[tuple[str, UUID, str], dict[str, float]] = {}
        self._feature_baselines: dict[tuple[str, UUID, str], dict[str, list[float]]] = {}
        self._peak_accuracy: dict[tuple[str, UUID, str], float] = {}
        self._emitted: set[tuple[str, UUID, str, str]] = set()
        self._events: dict[tuple[str, UUID], list[dict[str, Any]]] = defaultdict(list)

    @staticmethod
    def _key(tenant_id: str, space_id: UUID, category: str) -> tuple[str, UUID, str]:
        return tenant_id, space_id, category

    def set_baseline(self, tenant_id: str, space_id: UUID, category: str, *, actions: Mapping[str, float] | None = None,
                     factors: Mapping[str, Sequence[float]] | None = None) -> None:
        key = self._key(tenant_id, space_id, category)
        if actions is not None:
            self._action_baselines[key] = {str(name): float(value) for name, value in actions.items()}
        if factors is not None:
            self._feature_baselines[key] = {str(name): [float(value) for value in values]
                                            for name, values in factors.items()}

    def detect_accuracy_drop(self, outcomes: Sequence[bool], *, peak: float | None = None) -> dict[str, Any] | None:
        if len(outcomes) < self.accuracy_window:
            return None
        current = sum(bool(value) for value in outcomes[-self.accuracy_window:]) / self.accuracy_window
        prior_peak = current if peak is None else peak
        if prior_peak - current <= self.accuracy_drop:
            return None
        return {"regime_type": "accuracy_drop", "severity": "high" if prior_peak - current >= 0.10 else "medium",
                "rolling_accuracy": current, "peak_accuracy": prior_peak,
                "drop": prior_peak - current, "window": self.accuracy_window}

    def detect_action_distribution_shift(self, actions: Sequence[str], baseline: Mapping[str, float]) -> dict[str, Any] | None:
        if len(actions) < 2 or not baseline:
            return None
        support = list(baseline)
        current = Counter(actions)
        expected_total = len(actions)
        statistic = 0.0
        for name in set(support) | set(current):
            expected = max(float(baseline.get(name, 0.0)) * expected_total, 1e-9)
            statistic += (current.get(name, 0.0) - expected) ** 2 / expected
        p_value = _chi_square_p_value(statistic, max(1, len(set(support) | set(current)) - 1))
        if p_value >= self.action_p_value:
            return None
        return {"regime_type": "action_distribution_shift", "severity": "medium",
                "chi_square": statistic, "p_value": p_value,
                "current": _distribution(actions, support), "baseline": dict(baseline)}

    def detect_feature_shift(self, current: Mapping[str, Sequence[float]], baseline: Mapping[str, Sequence[float]],
                             *, threshold: float | None = None) -> dict[str, Any] | None:
        divergences: dict[str, float] = {}
        for name in set(current) | set(baseline):
            values = list(current.get(name, ()))
            reference = list(baseline.get(name, ()))
            if not values or not reference:
                continue
            lo, hi = min(reference), max(reference)
            width = (hi - lo) / 10.0 if hi > lo else 1.0
            def bucket(value: float) -> str:
                return str(max(0, min(9, int((value - lo) / width))))
            divergences[name] = _kl_divergence(
                _distribution(bucket(value) for value in values),
                _distribution(bucket(value) for value in reference))
        limit = self.feature_kl_threshold if threshold is None else threshold
        maximum = max(divergences.values(), default=0.0)
        if maximum <= limit:
            return None
        return {"regime_type": "feature_shift", "severity": "high" if maximum > limit * 2 else "medium",
                "kl_divergence": maximum, "threshold": limit, "factors": divergences}

    @staticmethod
    def detect_source_change(previous_source: str, current_source: str) -> dict[str, Any] | None:
        if not previous_source or previous_source == current_source:
            return None
        return {"regime_type": "source_change", "severity": "medium",
                "previous_source": previous_source, "current_source": current_source}

    def record(self, tenant_id: str, space_id: UUID, category: str, *, correct: bool, action: str,
               factors: Sequence[float] = (), at: datetime | None = None) -> list[dict[str, Any]]:
        key = self._key(tenant_id, space_id, category)
        observation = DecisionObservation(bool(correct), str(action), tuple(float(v) for v in factors),
                                          at or datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        history = self._observations[key]
        history.append(observation)
        del history[:-max(self.accuracy_window * 4, self.accuracy_window)]
        if key not in self._action_baselines and len(history) >= self.accuracy_window:
            self._action_baselines[key] = _distribution(item.action for item in history[:self.accuracy_window])
        if key not in self._feature_baselines and len(history) >= self.accuracy_window and history[0].factors:
            self._feature_baselines[key] = {
                str(index): [item.factors[index] for item in history[:self.accuracy_window]
                             if len(item.factors) > index]
                for index in range(len(history[0].factors))}
        outcomes = [item.correct for item in history]
        current = sum(outcomes[-self.accuracy_window:]) / min(len(outcomes), self.accuracy_window)
        self._peak_accuracy[key] = max(self._peak_accuracy.get(key, current), current)
        evidence: list[dict[str, Any]] = []
        accuracy = self.detect_accuracy_drop(outcomes, peak=self._peak_accuracy[key])
        if accuracy is not None:
            evidence.append(accuracy)
        baseline = self._action_baselines.get(key)
        if baseline is not None:
            shift = self.detect_action_distribution_shift([item.action for item in history[-self.accuracy_window:]], baseline)
            if shift is not None:
                evidence.append(shift)
        feature_baseline = self._feature_baselines.get(key)
        if feature_baseline is not None:
            feature_shift = self.detect_feature_shift(
                {str(index): [item.factors[index] for item in history[-self.accuracy_window:]
                              if len(item.factors) > index] for index in range(len(feature_baseline))},
                feature_baseline)
            if feature_shift is not None:
                evidence.append(feature_shift)
        events: list[dict[str, Any]] = []
        for item in evidence:
            event_type = str(item["regime_type"])
            event_key = (tenant_id, space_id, category, event_type)
            if event_key in self._emitted:
                continue
            event = {"id": uuid4(), "tenant_id": tenant_id, "space_id": space_id, "category": category,
                     "detected_at": datetime.now(timezone.utc), "regime_type": event_type,  # TIMING-SAFE: server-owned UTC timestamp
                     "severity": item.get("severity", "medium"), "evidence": item}
            self._emitted.add(event_key)
            self._events[(tenant_id, space_id)].append(event)
            events.append(event)
        return events

    def events(self, tenant_id: str, space_id: UUID, *, include_resolved: bool = True) -> list[dict[str, Any]]:
        rows = self._events.get((tenant_id, space_id), [])
        if include_resolved:
            return list(rows)
        return [row for row in rows if row.get("resolved_at") is None]

    def resolve(self, tenant_id: str, space_id: UUID, event_id: UUID, resolution: str) -> dict[str, Any] | None:
        for event in self._events.get((tenant_id, space_id), []):
            if event["id"] == event_id:
                event["resolution"] = resolution
                event["resolved_at"] = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
                return event
        return None

    def observations(self, tenant_id: str, space_id: UUID, category: str) -> list[DecisionObservation]:
        return list(self._observations.get(self._key(tenant_id, space_id, category), ()))
