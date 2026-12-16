"""Estimate the replacement value and economic benefit of verified JM knowledge."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


def _number(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


@dataclass
class JudgmentCapitalCalculator:
    """Calculate clearly-labelled, non-precision estimates for one space."""

    total_verified: int
    accuracy_by_category: Mapping[str, Any]
    cost_per_error: Mapping[str, float] = field(default_factory=dict)
    replacement_cost_per_decision: float = 50.0
    accuracy_without_learning: float = 0.55
    contributors: Mapping[str, int] = field(default_factory=dict)
    verified_by_month: Sequence[float] = field(default_factory=tuple)
    decisions_per_year: int = 2000

    def _categories(self) -> list[tuple[str, float, int]]:
        rows: list[tuple[str, float, int]] = []
        for category, value in self.accuracy_by_category.items():
            if isinstance(value, Mapping):
                accuracy = value.get("accuracy", value.get("accuracy_with_learning", 0.0))
                count = int(_number(value.get("verified", 0)))
            else:
                accuracy, count = value, 0
            rows.append((str(category), min(1.0, max(0.0, _number(accuracy))), max(0, count)))
        return rows

    def _accuracy(self) -> float:
        rows = self._categories()
        weighted = sum(accuracy * count for _, accuracy, count in rows)
        counts = sum(count for _, _, count in rows)
        if counts:
            return weighted / counts
        return sum(accuracy for _, accuracy, _ in rows) / len(rows) if rows else 0.0

    def _average_error_cost(self) -> float:
        rows = self._categories()
        weighted = sum(
            _number(self.cost_per_error.get(category, 100.0)) * (count or 1)
            for category, _, count in rows
        )
        denominator = sum(count or 1 for _, _, count in rows)
        return weighted / denominator if denominator else 100.0

    def _growth_rate(self) -> float:
        values = [_number(item) for item in self.verified_by_month[-3:]]
        if len(values) < 2:
            return values[-1] if values else 0.0
        return (values[-1] - values[0]) / (len(values) - 1)

    def calculate(self) -> dict[str, Any]:
        verified = max(0, int(self.total_verified))
        replacement = max(0.0, _number(self.replacement_cost_per_decision, 50.0))
        baseline = min(1.0, max(0.0, _number(self.accuracy_without_learning, 0.55)))
        accuracy = self._accuracy() if verified else 0.0
        annual_savings = ((accuracy - baseline) * max(0, int(self.decisions_per_year)) * self._average_error_cost()
                          if verified else 0.0)
        contributor_total = sum(max(0, int(value)) for value in self.contributors.values())
        top_contributor = max((max(0, int(value)) for value in self.contributors.values()), default=0)
        return {
            "capital_value": round(verified * replacement, 2),
            "annual_savings": round(annual_savings, 2),
            "knowledge_at_risk": round(top_contributor / verified, 6) if verified else 0.0,
            "capital_growth_rate": round(self._growth_rate(), 6),
            "estimate": True,
            "assumptions": {
                "total_verified": verified,
                "accuracy_with_learning": round(accuracy, 6),
                "accuracy_without_learning": baseline,
                "cost_per_error": {str(k): round(max(0.0, _number(v, 100.0)), 2)
                                   for k, v in self.cost_per_error.items()},
                "replacement_cost_per_decision": round(replacement, 2),
                "decisions_per_year": max(0, int(self.decisions_per_year)),
                "average_cost_per_error": round(self._average_error_cost(), 2),
                "top_contributor_decisions": top_contributor,
                "contributor_decisions": contributor_total,
                "label": "Estimate; not a financial valuation or precision forecast.",
            },
        }


__all__ = ["JudgmentCapitalCalculator"]
