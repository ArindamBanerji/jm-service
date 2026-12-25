"""Deterministic factor and outcome generation for the expertise journey."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

FACTOR_COUNT = 6
TIER_ONE = {"routine", "renewal", "invoice", "dispatch"}
TIER_TWO_OVERRIDES = {
    ("demo-alder", "warranty"),
}
CATEGORY_FACTOR_INDEX = {
    "routine": 0, "renewal": 1, "invoice": 2, "dispatch": 3,
    "warranty": 4, "appeal": 4, "expedite": 4, "recall": 5, "exception": 5,
}


def _vector(value: float) -> list[float]:
    return [value] * FACTOR_COUNT


def generate_factors(category: str, entity: str, seed: int) -> list[float]:
    """Return six deterministic factors for a category/entity ordinal."""
    if category in TIER_ONE:
        if seed < 20:
            return _vector(0.8 if seed % 2 == 0 else 0.2)
        values = _vector(0.52)
        values[CATEGORY_FACTOR_INDEX[category]] = 0.5
        return values

    if (entity, category) in TIER_TWO_OVERRIDES:
        value = 0.95 if seed in {0, 3} else (0.2 if seed % 2 else 0.8)
        return _vector(value)

    if category in {"warranty", "appeal", "expedite"}:
        return _vector(0.8 if seed % 2 == 0 else 0.2)

    value = 0.5 + (0.05 if (seed + len(entity)) % 2 else -0.05)
    return _vector(value)


def _matches(rule: Mapping[str, Any], factors: list[float]) -> bool:
    value = factors[int(rule["factor_index"])]
    threshold = float(rule["threshold"])
    return value > threshold if str(rule.get("operator", "gt")) == "gt" else value < threshold


def determine_truth(
    category: str,
    entity: str,
    factors: list[float],
    rules: Mapping[str, Mapping[str, Any]],
    entity_overrides: Mapping[str, Mapping[str, Mapping[str, Any]]] | None = None,
) -> str:
    """Resolve a category rule, applying an entity override when triggered."""
    base = rules[category]
    override = (entity_overrides or {}).get(entity, {}).get(category)
    if override is not None and _matches(override, factors):
        action = str(override["correct_action"])
        if action != "base":
            return action
    return str(base["correct_action"] if _matches(base, factors) else base["else_action"])
