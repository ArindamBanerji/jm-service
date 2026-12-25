"""Expert Panel configuration and deterministic CDK advisor workflow."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from math import ceil
from random import Random
from typing import Any

MODELED = "MODELED"
RISK_TIERS = ("will_show", "at_risk", "likely_no_show")
ETA_CONFIRM = 0.05
ETA_OVERRIDE = 0.01
COVERAGE_THRESHOLD = 0.05


def _get(row: Mapping[str, Any] | Any, key: str, default: Any = None) -> Any:
    return row.get(key, default) if isinstance(row, Mapping) else getattr(row, key, default)


def _modeled(values: dict[str, Any]) -> dict[str, Any]:
    values["evidence"] = MODELED
    values["label"] = MODELED
    return values


def configure_expert_panel() -> dict[str, Any]:
    """Return the CDK-specific Expert Panel policy."""
    return _modeled({
        "queue_order": "uncertainty_descending",
        "coverage_warning_threshold": COVERAGE_THRESHOLD,
        "verification_actions": {
            "endorse": {"eta": ETA_CONFIRM, "meaning": "advisor agrees with JM prediction"},
            "override": {"eta": ETA_OVERRIDE, "meaning": "advisor disagrees with JM prediction"},
            "record_outcome": {"meaning": "customer showed or no-showed ground truth"},
        },
    })


def uncertainty_first_queue(appointments: Iterable[Mapping[str, Any] | Any], limit: int = 10) -> list[Any]:
    """Return the highest-uncertainty appointments first, with stable ties."""
    if limit < 1:
        raise ValueError("limit must be positive")
    rows = list(appointments)
    return sorted(rows, key=lambda row: (
        float(_get(row, "uncertainty", _get(row, "uncertainty_score", 0.0)) or 0.0),
        str(_get(row, "appointment_id", _get(row, "id", ""))),
    ), reverse=True)[:limit]


def coverage_warning(scored_count: int, verified_count: int, threshold: float = COVERAGE_THRESHOLD) -> bool:
    """Whether verified coverage is below the Expert Panel warning threshold."""
    if scored_count < 0 or verified_count < 0 or verified_count > scored_count:
        raise ValueError("verification counts must satisfy 0 <= verified <= scored")
    if not 0 <= threshold <= 1:
        raise ValueError("threshold must be between zero and one")
    return scored_count == 0 or verified_count / scored_count < threshold


def verification_eta(action: str) -> float:
    normalized = str(action).strip().lower().replace("-", "_")
    if normalized in {"endorse", "confirm", "agree"}:
        return ETA_CONFIRM
    if normalized in {"override", "correct", "disagree"}:
        return ETA_OVERRIDE
    raise ValueError(f"Unknown advisor action: {action}")


def apply_verification_eta(current: float, target: float, action: str) -> float:
    """Apply the configured learning rate for an advisor action."""
    eta = verification_eta(action)
    return float(current) + eta * (float(target) - float(current))


def _tier_accuracy(rows: Sequence[Any], tier: str) -> dict[str, Any]:
    selected = [row for row in rows if _get(row, "prediction") == tier]
    correct = 0
    for row in selected:
        actual_tier = _get(row, "actual_tier")
        if actual_tier is None:
            actual = str(_get(row, "actual_outcome", "")).lower()
            actual_tier = "will_show" if actual in {"show", "showed", "attended"} else "likely_no_show"
        correct += int(actual_tier == tier)
    return _modeled({"scored": len(selected), "correct": correct,
                     "accuracy": correct / len(selected) if selected else None})


def _gate_status(rows: Sequence[Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for tier in RISK_TIERS:
        scored = sum(_get(row, "prediction") == tier for row in rows)
        verified = sum(_get(row, "prediction") == tier and _get(row, "verified", False) for row in rows)
        floor = max(1, ceil(scored * COVERAGE_THRESHOLD))
        result[tier] = _modeled({"scored": scored, "verified": verified, "verification_floor": floor,
                                 "status": "OPEN" if verified >= floor else "CLOSED"})
    return result


def _default_appointments(count: int = 42, seed: int = 42) -> list[dict[str, Any]]:
    rng = Random(seed)
    appointments: list[dict[str, Any]] = []
    for index in range(count):
        tier = RISK_TIERS[index % len(RISK_TIERS)]
        actual_tier = tier if rng.random() >= 0.18 else RISK_TIERS[(RISK_TIERS.index(tier) + 1) % len(RISK_TIERS)]
        appointments.append({
            "appointment_id": f"CDK-DAY-{index + 1:03d}",
            "prediction": tier,
            "actual_tier": actual_tier,
            "actual_outcome": "show" if actual_tier == "will_show" else "no_show",
            "uncertainty": round(0.20 + (index * 0.017) % 0.79, 4),
            "category": tier,
        })
    return appointments


def simulate_advisor_workflow(
    appointments: Iterable[Any] | None = None, *, seed: int = 42,
) -> dict[str, Any]:
    """Simulate 42 scored appointments, top-10 review, and end-of-day truth."""
    scored: list[Any] = list(appointments) if appointments is not None else _default_appointments(42, seed)
    if len(scored) != 42:
        raise ValueError("CDK advisor day must contain exactly 42 appointments")
    queue = uncertainty_first_queue(scored, limit=10)
    advisor_rows: list[dict[str, Any]] = []
    for index, row in enumerate(queue):
        advisor_rows.append(_modeled({
            "appointment_id": _get(row, "appointment_id", _get(row, "id")),
            "advisor_action": "endorse" if index < 7 else "override",
            "eta": ETA_CONFIRM if index < 7 else ETA_OVERRIDE,
            "uncertainty": _get(row, "uncertainty", _get(row, "uncertainty_score")),
            "verified": True,
            "ground_truth_recorded": False,
        }))
    completed = []
    for row in scored:
        values = dict(row) if isinstance(row, Mapping) else vars(row)
        completed.append(_modeled({**values, "verified": True, "ground_truth_recorded": True}))
    return _modeled({
        "scored_count": len(scored),
        "queue_size": len(queue),
        "queue": queue,
        "advisor_verifications": advisor_rows,
        "endorse_count": 7,
        "override_count": 3,
        "batch_verified_count": len(completed),
        "batch_verifications": completed,
        "coverage": len(completed) / len(scored),
        "coverage_warning": coverage_warning(len(scored), len(completed)),
        "accuracy_by_tier": {tier: _tier_accuracy(completed, tier) for tier in RISK_TIERS},
        "gate_status": _gate_status(completed),
        "policy": configure_expert_panel(),
    })

