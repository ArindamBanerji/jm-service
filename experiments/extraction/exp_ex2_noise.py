"""EXP-EX-2: measure ProfileScorer corruption from extracted-factor noise."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import numpy as np

from experiments.extraction.scorer_utils import (
    DECISIONS,
    FACTORS,
    build_batch,
    centroid_drift,
    evaluate,
    make_scorer,
    recovery_decisions,
)

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "artifacts" / "extraction" / "ex2_noise_results.json"
LEVELS = (0.05, 0.10, 0.15, 0.20)


def noisy_factor(batch: Any, level: float, mode: str, seed: int) -> Any:
    rng = np.random.default_rng(seed)
    noise_decision = rng.random(len(batch.factors)) < level
    perturbation = rng.uniform(-0.3, 0.3, size=batch.factors.shape)
    if mode == "realistic":
        variances = np.var(batch.factors, axis=0)
        selected = np.argsort(variances)[-2:]
        perturbation = np.zeros_like(batch.factors)
        perturbation[:, selected] = rng.uniform(-0.2, 0.2, size=(len(batch.factors), 2))
    return lambda index, factors: np.clip(
        factors + perturbation[index] if noise_decision[index] else factors, 0.0, 1.0
    )


def run_arm(batch: Any, level: float, mode: str, seed: int) -> dict[str, Any]:
    baseline_model = make_scorer()
    baseline = evaluate(batch, lambda _index, factors: factors, scorer=baseline_model)
    reference = np.array(baseline_model.centroids, copy=True)
    model = make_scorer()
    if mode == "mixed":
        rng = np.random.default_rng(seed)
        selected = rng.random(DECISIONS) < 0.30
        noisy = noisy_factor(batch, 0.10, "uniform", seed + 1)
        factor_fn = lambda index, factors: noisy(index, factors) if selected[index] else factors
    else:
        factor_fn = noisy_factor(batch, level, mode, seed)
    result = evaluate(batch, factor_fn, scorer=model)
    baseline_accuracy = float(cast(float, baseline["accuracy"]))
    recovery = recovery_decisions(model, batch, baseline_accuracy)
    statuses = cast(list[str], result["statuses"])
    accuracy = float(cast(float, result["accuracy"]))
    return {
        "arm": mode,
        "noise_rate": level,
        "centroid_drift": centroid_drift(model, reference),
        "accuracy": accuracy,
        "accuracy_delta_pp": (accuracy - baseline_accuracy) * 100,
        "baseline_accuracy": baseline_accuracy,
        "gate_closes": bool(result["gate_closes"]),
        "recovery_decisions": recovery,
        "ambiguous_factors": [int(value) for value in np.argsort(np.var(batch.factors, axis=0))[-2:]],
    }


def main() -> None:
    batch = build_batch()
    rows: list[dict[str, Any]] = []
    for level in LEVELS:
        for mode in ("uniform", "realistic"):
            rows.append(run_arm(batch, level, mode, int(level * 1000)))
    rows.append(run_arm(batch, 0.10, "mixed", 7010))
    result = {
        "gae_version": "0.9.0",
        "seed": 42,
        "decisions": DECISIONS,
        "factors": FACTORS,
        "arms": rows,
        "decision_rule": "At 10% noise, >3pp accuracy loss is KILL or shadow-only.",
    }
    OUTPUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for row in rows:
        print(f"{row['arm']:9} {row['noise_rate']:.0%} delta={row['accuracy_delta_pp']:+.2f}pp drift={row['centroid_drift']:.4f} gate_closes={row['gate_closes']}")


if __name__ == "__main__":
    main()
