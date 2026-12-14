"""Measured CDK-09 regime-break replay over six category gates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .engine import DriftEngine

SEEDS = (21, 42, 73)
CATEGORIES = (
    "maintenance",
    "repair",
    "recall",
    "warranty",
    "diagnostic",
    "tire_service",
)
ARTIFACT = Path(__file__).resolve().parents[1] / "results" / "CDK-09-drift.json"


def _engine(seed: int, threshold: float = 0.75) -> DriftEngine:
    engine = DriftEngine(
        scorer={"scenario": "CDK-09", "seed": seed},
        threshold=threshold,
        window=20,
        reopen_minimum=20,
        regime_break_index=200,
        close_after=18,
    )
    for category in CATEGORIES:
        engine.prime(category, [True] * 20, verified=40)
    return engine


def run(seed: int, threshold: float = 0.75) -> dict[str, Any]:
    """Run 200 steady decisions, a 40-case recall flood, then recovery."""
    engine = _engine(seed, threshold)
    checkpoints: list[dict[str, Any]] = []

    for decision in range(1, 200):
        category = CATEGORIES[(decision - 1) % len(CATEGORIES)]
        engine.record(decision, category, True)
        if decision % 20 == 0:
            checkpoints.append(_checkpoint(engine, decision))

    for decision in range(200, 240):
        engine.record(decision, "recall", False)
        if decision % 20 == 0:
            checkpoints.append(_checkpoint(engine, decision))

    for decision in range(240, 260):
        engine.record(decision, "recall", True)
        if decision % 20 == 0:
            checkpoints.append(_checkpoint(engine, decision))

    for decision in range(260, 501):
        category = CATEGORIES[(decision - 260) % len(CATEGORIES)]
        engine.record(decision, category, True)
        if decision % 20 == 0:
            checkpoints.append(_checkpoint(engine, decision))

    transitions = [transition.__dict__ for transition in engine.transitions]
    return {
        "scenario": "CDK-09",
        "seed": seed,
        "threshold": threshold,
        "regime_break": {
            "decision_index": 200,
            "category": "recall",
            "appointments": 40,
        },
        "checkpoints": checkpoints,
        "transitions": transitions,
        "other_categories": {
            category: [
                transition
                for transition in transitions
                if transition["category"] == category
            ]
            for category in CATEGORIES
            if category != "recall"
        },
    }


def _checkpoint(engine: DriftEngine, decision: int) -> dict[str, Any]:
    return {
        "decision_index": decision,
        "gates": {
            category: snapshot.__dict__
            for category, snapshot in engine.checkpoint(decision).items()
        },
    }


def write(output: Path = ARTIFACT) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {"scenario": "CDK-09", "runs": [run(seed) for seed in SEEDS]},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return output


if __name__ == "__main__":
    write()
