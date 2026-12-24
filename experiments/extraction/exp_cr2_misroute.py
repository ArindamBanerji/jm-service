"""EXP-CR-2: measure cross-category contamination from misrouting."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import numpy as np

from experiments.extraction.scorer_utils import CATEGORIES, DECISIONS, build_batch, centroid_drift, evaluate, make_scorer

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "artifacts" / "extraction" / "cr2_misroute_results.json"
LEVELS = (0.05, 0.10, 0.15)


def route_fn(batch: Any, level: float, seed: int):
    rng = np.random.default_rng(seed)
    misrouted = rng.random(len(batch.categories)) < level
    routes = np.array(batch.categories, copy=True)
    for index in np.flatnonzero(misrouted):
        choices = [category for category in range(CATEGORIES) if category != routes[index]]
        routes[index] = rng.choice(choices)
    return lambda index, _category: int(routes[index])


def run_condition(batch: Any, level: float, seed: int) -> dict[str, Any]:
    clean_model = make_scorer()
    clean = evaluate(batch, lambda _index, factors: factors, scorer=clean_model)
    clean_centroids = np.array(clean_model.centroids, copy=True)
    model = make_scorer()
    result = evaluate(batch, lambda _index, factors: factors, route_fn(batch, level, seed), model)
    accuracy = float(cast(float, result["accuracy"]))
    clean_accuracy = float(cast(float, clean["accuracy"]))
    drift = np.linalg.norm(np.asarray(model.centroids) - clean_centroids, axis=(1, 2))
    return {
        "misroute_rate": level,
        "accuracy": accuracy,
        "accuracy_delta_pp": (accuracy - clean_accuracy) * 100,
        "centroid_drift": centroid_drift(model, clean_centroids),
        "per_category_drift": drift.tolist(),
        "cross_contamination": bool(np.any(drift > 0.05)),
        "gate_closes": bool(result["gate_closes"]),
    }


def main() -> None:
    batch = build_batch()
    rows = [run_condition(batch, level, int(level * 1000)) for level in LEVELS]
    result = {
        "gae_version": "0.9.0",
        "seed": 42,
        "decisions": DECISIONS,
        "conditions": rows,
        "decision_rule": "At 10% misroute, >3pp accuracy loss is KILL for auto-routing.",
    }
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for row in rows:
        print(f"{row['misroute_rate']:.0%} delta={row['accuracy_delta_pp']:+.2f}pp drift={row['centroid_drift']:.4f} cross_contamination={row['cross_contamination']}")


if __name__ == "__main__":
    main()
