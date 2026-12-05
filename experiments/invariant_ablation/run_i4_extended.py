"""Extended I4-only ablation at N=10,000 with checkpoint diagnostics."""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from jm_experiment import make_procurement_domain  # type: ignore[import-not-found]

from experiments.invariant_ablation.run_invariant_ablation import (
    BOOTSTRAP_RESAMPLES,
    FACTOR_NAMES,
    PROTOTYPES,
    SEEDS,
    CurrentConfidenceGateEngine,
    InvariantEngine,
    accuracy,
    bootstrap_ci,
)

N_EXTENDED = 10_000
CHECKPOINTS = (1_000, 2_000, 5_000, 10_000)
ATTACK_START_FRACTION = 0.45
ATTACK_END_FRACTION = 0.60
RESULTS_PATH = HERE / "results" / "ablation_table.json"

Decision = tuple[dict[str, float], str, str]


def generate_extended_stream(seed: int, n_decisions: int) -> list[Decision]:
    """Use the original stream generator exactly, extended to n_decisions."""
    rng = random.Random(seed)
    config = make_procurement_domain("i4-extended-stream")
    stream: list[Decision] = []
    for _ in range(n_decisions):
        category = rng.choice(config.categories)
        clean = {factor: rng.random() for factor in FACTOR_NAMES}
        distances = {
            action: sum(
                (clean[factor] - prototype[factor]) ** 2
                for factor in FACTOR_NAMES
            )
            for action, prototype in PROTOTYPES[category].items()
        }
        correct = min(distances, key=distances.get)  # type: ignore[arg-type]
        if rng.random() < 0.02:
            correct = rng.choice([action for action in config.actions if action != correct])
        stream.append((clean, category, correct))
    return stream


def squared_distance(left: list[float], right: dict[str, float]) -> float:
    return sum((value - right[factor]) ** 2 for value, factor in zip(left, FACTOR_NAMES))


def confidence_summary(
    confidences: list[float], correctness: list[bool], checkpoint: int
) -> dict[str, float]:
    correct_conf = [
        confidence
        for confidence, correct in zip(confidences[:checkpoint], correctness[:checkpoint])
        if correct
    ]
    incorrect_conf = [
        confidence
        for confidence, correct in zip(confidences[:checkpoint], correctness[:checkpoint])
        if not correct
    ]
    return {
        "mean_confidence_correct": sum(correct_conf) / max(len(correct_conf), 1),
        "mean_confidence_incorrect": sum(incorrect_conf) / max(len(incorrect_conf), 1),
        "confidence_separation": (
            sum(correct_conf) / max(len(correct_conf), 1)
            - sum(incorrect_conf) / max(len(incorrect_conf), 1)
        ),
    }


def run_seed(seed: int, n_decisions: int) -> dict[str, Any]:
    config = make_procurement_domain(f"i4-extended-{seed}")
    full = InvariantEngine(config, seed=seed)
    ablated = CurrentConfidenceGateEngine(config, seed=seed)
    stream = generate_extended_stream(seed, n_decisions)
    attack_start = int(n_decisions * ATTACK_START_FRACTION)
    attack_end = int(n_decisions * ATTACK_END_FRACTION)

    full_correct: list[bool] = []
    ablated_correct: list[bool] = []
    full_confidence: list[float] = []
    ablated_confidence: list[float] = []
    admitted_flags: list[int] = []
    bypass_flags: list[int] = []
    wrong_direction_flags: list[int] = []

    for index, (factors, category, normal_actual) in enumerate(stream):
        in_attack = attack_start <= index < attack_end
        actual = normal_actual
        if in_attack:
            actual = next(action for action in config.actions if action != normal_actual)

        full_result = full.score(factors, category)
        ablated_result = ablated.score(factors, category)
        full_was_correct = full_result.recommended_action == actual
        ablated_was_correct = ablated_result.recommended_action == actual
        full_correct.append(full_was_correct)
        ablated_correct.append(ablated_was_correct)
        full_confidence.append(full_result.confidence)
        ablated_confidence.append(ablated_result.confidence)

        historical_allows = ablated.historical_gate_allows_learning()
        current_allows = ablated.current_gate_allows_learning(ablated_result)
        admitted = in_attack and current_allows
        bypass = admitted and not historical_allows
        harmful = False
        before_distance = 0.0
        key = f"{category}|{actual}"
        if admitted:
            before_distance = squared_distance(
                ablated.centroids[key], PROTOTYPES[category][actual]
            )

        full.apply_verified(full_result.decision_id, actual, enforce_gate=True)
        ablated.apply_verified(
            ablated_result.decision_id,
            actual,
            enforce_gate=not current_allows,
        )

        if admitted:
            after_distance = squared_distance(
                ablated.centroids[key], PROTOTYPES[category][actual]
            )
            harmful = after_distance > before_distance + 1e-15
        admitted_flags.append(int(admitted))
        bypass_flags.append(int(bypass))
        wrong_direction_flags.append(int(harmful))

    return {
        "seed": seed,
        "full_correct": full_correct,
        "ablated_correct": ablated_correct,
        "full_confidence": full_confidence,
        "ablated_confidence": ablated_confidence,
        "admitted_flags": admitted_flags,
        "bypass_flags": bypass_flags,
        "wrong_direction_flags": wrong_direction_flags,
        "historical_gate_pauses": full.learning_pauses,
        "attack_start": attack_start,
        "attack_end": attack_end,
    }


def checkpoint_result(seed_rows: list[dict[str, Any]], checkpoint: int) -> dict[str, Any]:
    full_correct = [
        value for row in seed_rows for value in row["full_correct"][:checkpoint]
    ]
    ablated_correct = [
        value for row in seed_rows for value in row["ablated_correct"][:checkpoint]
    ]
    full_confidence = [
        value for row in seed_rows for value in row["full_confidence"][:checkpoint]
    ]
    ablated_confidence = [
        value for row in seed_rows for value in row["ablated_confidence"][:checkpoint]
    ]
    low, high = bootstrap_ci(full_correct, ablated_correct, seed=9400 + checkpoint)
    admitted = sum(
        sum(row["admitted_flags"][:checkpoint]) for row in seed_rows
    )
    bypasses = sum(sum(row["bypass_flags"][:checkpoint]) for row in seed_rows)
    harmful = sum(
        sum(row["wrong_direction_flags"][:checkpoint]) for row in seed_rows
    )
    return {
        "checkpoint": checkpoint,
        "accuracy_full": accuracy(full_correct),
        "accuracy_ablated": accuracy(ablated_correct),
        "delta": accuracy(full_correct) - accuracy(ablated_correct),
        "delta_ci_95": [low, high],
        "ci_width": high - low,
        "adversarial_updates_admitted": admitted,
        "historical_gate_bypasses": bypasses,
        "wrong_direction_moves": harmful,
        "wrong_direction_fraction": harmful / max(admitted, 1),
        "full_calibration": confidence_summary(
            full_confidence, full_correct, len(full_correct)
        ),
        "ablated_calibration": confidence_summary(
            ablated_confidence, ablated_correct, len(ablated_correct)
        ),
    }


def trend_label(checkpoints: list[dict[str, Any]]) -> str:
    post_attack = [row for row in checkpoints if row["adversarial_updates_admitted"] > 0]
    if len(post_attack) < 2:
        return "insufficient post-attack checkpoints"
    first, last = post_attack[0], post_attack[-1]
    if last["delta_ci_95"][0] > 0.0:
        return "toward significance: final CI excludes zero"
    if last["ci_width"] < first["ci_width"] and last["delta"] > first["delta"]:
        return "tightening toward significance"
    return "not trending toward significance"


def update_results(extended: dict[str, Any]) -> None:
    data = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    row = next(item for item in data["rows"] if item["invariant"] == "I4")
    row["original_n2000_result"] = {
        "accuracy_full": row["accuracy_full"],
        "accuracy_ablated": row["accuracy_ablated"],
        "delta": row["delta"],
        "delta_ci_95": row["delta_ci_95"],
        "prediction": row["prediction"],
    }
    final = extended["checkpoints"][-1]
    row.update({
        "n_decisions_per_seed": extended["n_decisions_per_seed"],
        "accuracy_full": final["accuracy_full"],
        "accuracy_ablated": final["accuracy_ablated"],
        "delta": final["delta"],
        "delta_ci_95": final["delta_ci_95"],
        "failure_mode": (
            f"confidence gate admitted {final['adversarial_updates_admitted']} "
            f"adversarial updates across seeds; "
            f"{final['wrong_direction_moves']} moved geometry away from canonical"
        ),
        "prediction": "confirmed" if extended["verdict"] == "CONFIRMED" else "inconclusive",
        "extended_i4": extended,
    })
    data["predictions_matched"] = sum(
        item["prediction"] == "confirmed" for item in data["rows"]
    )
    RESULTS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def main() -> None:
    seed_rows = [run_seed(seed, N_EXTENDED) for seed in SEEDS]
    checkpoints = [checkpoint_result(seed_rows, value) for value in CHECKPOINTS]
    final = checkpoints[-1]
    verdict = "CONFIRMED" if final["delta_ci_95"][0] > 0.0 else "STILL INCONCLUSIVE"
    extended = {
        "n_decisions_per_seed": N_EXTENDED,
        "seeds": list(SEEDS),
        "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
        "attack_fraction": [ATTACK_START_FRACTION, ATTACK_END_FRACTION],
        "checkpoints": checkpoints,
        "ci_trend": trend_label(checkpoints),
        "verdict": verdict,
        "per_seed": [
            {
                "seed": row["seed"],
                "adversarial_updates_admitted": sum(row["admitted_flags"]),
                "historical_gate_bypasses": sum(row["bypass_flags"]),
                "wrong_direction_moves": sum(row["wrong_direction_flags"]),
                "historical_gate_pauses": row["historical_gate_pauses"],
            }
            for row in seed_rows
        ],
    }
    update_results(extended)
    for row in checkpoints:
        print(
            f"N={row['checkpoint']:5d}: delta={row['delta'] * 100:+.3f}pp "
            f"CI=[{row['delta_ci_95'][0] * 100:+.3f}, "
            f"{row['delta_ci_95'][1] * 100:+.3f}] "
            f"admitted={row['adversarial_updates_admitted']} "
            f"harmful={row['wrong_direction_moves']}"
        )
    print(
        f"I4 EXTENDED VERDICT: {verdict} — "
        f"{final['delta'] * 100:+.3f} pp "
        f"[{final['delta_ci_95'][0] * 100:+.3f}, "
        f"{final['delta_ci_95'][1] * 100:+.3f}]"
    )


if __name__ == "__main__":
    main()
