"""Synthetic GLVQ modality check for the CDK-09 recall population."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from random import Random
from typing import Any

from .recall_drift import CATEGORIES, MODELED, RECALL, _profile

ARTIFACT_DIR = Path("artifacts/cdk/recall_drift_v1")


def detect_modality(
    factor_rows: Sequence[Sequence[float]], *, category: str = "unknown", min_cluster_size: int = 3,
) -> dict[str, Any]:
    """Detect a large two-cluster gap in factor profiles for GLVQ routing."""
    if min_cluster_size < 1:
        raise ValueError("min_cluster_size must be positive")
    if not factor_rows:
        return {"category": category, "modality": "insufficient_data", "prototype_count": 1,
                "sample_count": 0, "evidence": MODELED, "label": MODELED}
    width = len(factor_rows[0])
    if width < 1 or any(len(row) != width for row in factor_rows):
        raise ValueError("factor rows must have the same non-zero width")
    if len(factor_rows) < min_cluster_size * 2:
        return {"category": category, "modality": "insufficient_data", "prototype_count": 1,
                "sample_count": len(factor_rows), "evidence": MODELED, "label": MODELED}
    projection = sorted(sum(float(value) for value in row) / width for row in factor_rows)
    gaps = [(projection[index + 1] - projection[index], index) for index in range(len(projection) - 1)]
    gap, index = max(gaps)
    left_size, right_size = index + 1, len(projection) - index - 1
    bimodal = gap >= 0.20 and left_size >= min_cluster_size and right_size >= min_cluster_size
    return {"category": category, "modality": "bimodal" if bimodal else "unimodal",
            "prototype_count": 2 if bimodal else 1, "sample_count": len(factor_rows),
            "largest_projection_gap": round(gap, 4), "evidence": MODELED, "label": MODELED}


def run_modality_check(*, seed: int = 42) -> dict[str, Any]:
    """Check steady state and recall-flood factor populations per category."""
    rng = Random(seed)
    rows: dict[str, dict[str, Any]] = {}
    for category in CATEGORIES:
        steady = [_profile(rng, .50, .08) for _ in range(36)]
        if category == RECALL:
            flood = [_profile(rng, .20, .05) for _ in range(20)] + [_profile(rng, .84, .05) for _ in range(20)]
        else:
            flood = [_profile(rng, .50, .08) for _ in range(40)]
        steady_result = detect_modality(steady, category=category)
        flood_result = detect_modality(flood, category=category)
        rows[category] = {
            "steady_state": steady_result,
            "recall_flood": flood_result,
            "switched_to_multi_prototype": flood_result["prototype_count"] > steady_result["prototype_count"],
            "evidence": MODELED,
            "label": MODELED,
        }
    return {"scenario": "CDK-09", "categories": rows, "evidence": MODELED, "label": MODELED,
            "caveat": "SIMULATED modality heuristic; pilot-scale GLVQ validation remains required"}


def run(output_dir: str | Path = ARTIFACT_DIR, *, seed: int = 42) -> dict[str, Any]:
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    results = run_modality_check(seed=seed)
    (folder / "modality_check.json").write_text(json.dumps(results, indent=2, sort_keys=True), encoding="utf-8")
    return results


if __name__ == "__main__":
    run()

