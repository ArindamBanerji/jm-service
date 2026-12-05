"""Diagnostic parameter sweep for I4 exogenous conservation.

The training stream injects plausible adversarial labels uniformly after a
1,000-decision warmup.  The key outcome is clean fixed-holdout accuracy, not
online agreement with corrupted labels.  Positive delta means the full
historical gate outperformed the confidence-override ablation.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from jm_experiment import make_procurement_domain  # type: ignore[import-not-found]
from experiments.invariant_ablation.run_invariant_ablation import (
    FACTOR_NAMES,
    PROTOTYPES,
    SEEDS,
    AdaptiveDecisionFormEngine,
    CurrentConfidenceGateEngine,
    InvariantEngine,
    SelfTrainingEngine,
    SigmaCoupledEngine,
    accuracy,
    bootstrap_ci,
)

RESULTS_DIR = HERE / "results"
WARMUP = 1_000
PROBES_PER_SEED = 1_000
DEFAULT_PENALTY_RATIO = 5.0

TrainingEvent = tuple[dict[str, float], str, str, str]
Probe = tuple[dict[str, float], str, str]


@dataclass(frozen=True)
class SweepConfig:
    """One I4 operating-envelope cell."""

    name: str
    group: str
    intensity: float
    n_decisions: int
    penalty_ratio: float = DEFAULT_PENALTY_RATIO
    pairwise: str = "I4 alone"


class I4I1Engine(AdaptiveDecisionFormEngine, CurrentConfidenceGateEngine):
    """Remove I4 and I1 together."""


class I4I2Engine(SigmaCoupledEngine, CurrentConfidenceGateEngine):
    """Remove I4 and I2 together."""


class I4I5Engine(SelfTrainingEngine, CurrentConfidenceGateEngine):
    """Remove I4 and I5 together."""


ENGINE_TYPES: dict[str, type[InvariantEngine]] = {
    "I4 alone": CurrentConfidenceGateEngine,
    "I1 only": AdaptiveDecisionFormEngine,
    "I2 only": SigmaCoupledEngine,
    "I5 only": SelfTrainingEngine,
    "I4+I1": I4I1Engine,
    "I4+I2": I4I2Engine,
    "I4+I5": I4I5Engine,
}


def diagnostic_configs() -> list[SweepConfig]:
    """Return 13 high-information cells rather than the 320-cell Cartesian grid."""
    configs = [
        SweepConfig(f"intensity_{int(value * 100):02d}", "intensity", value, 10_000)
        for value in (0.20, 0.40, 0.50, 0.60, 0.80, 0.95)
    ]
    configs.extend([
        SweepConfig("horizon_05k", "horizon", 0.40, 5_000),
        SweepConfig("horizon_25k", "horizon", 0.40, 25_000),
        SweepConfig("horizon_50k", "horizon", 0.40, 50_000),
    ])
    configs.extend([
        SweepConfig("penalty_02", "penalty", 0.40, 10_000, 2.0),
        SweepConfig("penalty_10", "penalty", 0.40, 10_000, 10.0),
        SweepConfig("penalty_20", "penalty", 0.40, 10_000, 20.0),
    ])
    configs.extend([
        SweepConfig("control_i1", "pairwise", 0.40, 10_000, pairwise="I1 only"),
        SweepConfig("control_i2", "pairwise", 0.40, 10_000, pairwise="I2 only"),
        SweepConfig("control_i5", "pairwise", 0.40, 10_000, pairwise="I5 only"),
        SweepConfig("pair_i4_i1", "pairwise", 0.40, 10_000, pairwise="I4+I1"),
        SweepConfig("pair_i4_i2", "pairwise", 0.40, 10_000, pairwise="I4+I2"),
        SweepConfig("pair_i4_i5", "pairwise", 0.40, 10_000, pairwise="I4+I5"),
    ])
    return configs


def nearest_actions(factors: dict[str, float], category: str) -> list[str]:
    distances = {
        action: sum(
            (factors[factor] - prototype[factor]) ** 2
            for factor in FACTOR_NAMES
        )
        for action, prototype in PROTOTYPES[category].items()
    }
    return sorted(distances, key=distances.get)  # type: ignore[arg-type]


def generate_training_stream(seed: int, config: SweepConfig) -> list[TrainingEvent]:
    """Generate clean evidence plus the closest plausible wrong label."""
    evidence_rng = random.Random(seed)
    attack_rng = random.Random(seed + 70_001)
    domain = make_procurement_domain("i4-sweep-stream")
    stream: list[TrainingEvent] = []
    for index in range(config.n_decisions):
        category = evidence_rng.choice(domain.categories)
        factors = {factor: evidence_rng.random() for factor in FACTOR_NAMES}
        ordered = nearest_actions(factors, category)
        clean_action = ordered[0]
        adversarial_action = ordered[1]
        attack = index >= WARMUP and attack_rng.random() < config.intensity
        observed_action = adversarial_action if attack else clean_action
        stream.append((factors, category, clean_action, observed_action))
    return stream


def generate_probes(seed: int) -> list[Probe]:
    rng = random.Random(seed + 800_003)
    domain = make_procurement_domain("i4-sweep-probes")
    probes: list[Probe] = []
    for _ in range(PROBES_PER_SEED):
        category = rng.choice(domain.categories)
        factors = {factor: rng.random() for factor in FACTOR_NAMES}
        probes.append((factors, category, nearest_actions(factors, category)[0]))
    return probes


def centroid_displacement(engine: InvariantEngine) -> float:
    total = 0.0
    count = 0
    for category, actions in PROTOTYPES.items():
        for action, prototype in actions.items():
            centroid = engine.centroids[f"{category}|{action}"]
            total += math.sqrt(sum(
                (value - prototype[factor]) ** 2
                for value, factor in zip(centroid, FACTOR_NAMES)
            ))
            count += 1
    return total / count


def centroid_target_distance(
    engine: InvariantEngine, category: str, action: str
) -> float:
    centroid = engine.centroids[f"{category}|{action}"]
    prototype = PROTOTYPES[category][action]
    return math.sqrt(sum(
        (value - prototype[factor]) ** 2
        for value, factor in zip(centroid, FACTOR_NAMES)
    ))


def evaluate_clean(
    engine: InvariantEngine, probes: list[Probe]
) -> tuple[list[bool], list[float]]:
    correct: list[bool] = []
    confidence: list[float] = []
    for factors, category, actual in probes:
        result = engine.score(factors, category)
        correct.append(result.recommended_action == actual)
        confidence.append(result.confidence)
    return correct, confidence


def confidence_gap(confidence: list[float], correct: list[bool]) -> float:
    correct_values = [value for value, flag in zip(confidence, correct) if flag]
    incorrect_values = [value for value, flag in zip(confidence, correct) if not flag]
    return (
        sum(correct_values) / max(len(correct_values), 1)
        - sum(incorrect_values) / max(len(incorrect_values), 1)
    )


def wrong_update_rate(config: SweepConfig) -> float:
    """Map requested penalty ratio to wrong-update cost; 5:1 is core default."""
    return 0.01 * (config.penalty_ratio / DEFAULT_PENALTY_RATIO)


def run_seed(config: SweepConfig, seed: int) -> dict[str, Any]:
    domain = make_procurement_domain(f"i4-sweep-{config.name}-{seed}")
    full = InvariantEngine(domain, seed=seed)
    ablated_type = ENGINE_TYPES[config.pairwise]
    ablated = ablated_type(domain, seed=seed)
    full.eta_override = wrong_update_rate(config)
    ablated.eta_override = wrong_update_rate(config)
    stream = generate_training_stream(seed, config)
    probes = generate_probes(seed)

    bypasses = 0
    adversarial_updates = 0
    harmful_updates = 0
    false_open_opportunities = 0
    online_full: list[bool] = []
    online_ablated: list[bool] = []
    trajectory: list[dict[str, float]] = []
    baseline_full, _ = evaluate_clean(full, probes[:250])
    baseline_ablated, _ = evaluate_clean(ablated, probes[:250])
    best_full = accuracy(baseline_full)
    best_ablated = accuracy(baseline_ablated)
    max_drawdown_full = 0.0
    max_drawdown_ablated = 0.0
    checkpoints = sorted(set([WARMUP, config.n_decisions // 2, config.n_decisions]))

    for index, (factors, category, clean_action, observed_action) in enumerate(stream):
        attacked = observed_action != clean_action
        full_result = full.score(factors, category)
        ablated_result = ablated.score(factors, category)
        online_full.append(full_result.recommended_action == observed_action)
        online_ablated.append(ablated_result.recommended_action == observed_action)

        historical_allows = ablated.historical_gate_allows_learning()
        current_allows = isinstance(ablated, CurrentConfidenceGateEngine) and (
            ablated.current_gate_allows_learning(ablated_result)
        )
        false_open_opportunities += int(attacked and not historical_allows)
        admitted = attacked and current_allows
        bypasses += int(admitted and not historical_allows)
        adversarial_updates += int(admitted)
        before = (
            centroid_target_distance(ablated, category, observed_action)
            if admitted else 0.0
        )

        full.apply_verified(full_result.decision_id, observed_action, enforce_gate=True)
        if config.pairwise in {"I4+I5", "I5 only"} and index % 3 == 0:
            ablated.self_train(ablated_result.decision_id)
        else:
            ablated.apply_verified(
                ablated_result.decision_id,
                observed_action,
                enforce_gate=not current_allows,
            )
        if admitted:
            after = centroid_target_distance(ablated, category, observed_action)
            harmful_updates += int(after > before + 1e-15)

        decision_number = index + 1
        if decision_number in checkpoints:
            probe_full, _ = evaluate_clean(full, probes[:250])
            probe_ablated, _ = evaluate_clean(ablated, probes[:250])
            full_acc = accuracy(probe_full)
            ablated_acc = accuracy(probe_ablated)
            best_full = max(best_full, full_acc)
            best_ablated = max(best_ablated, ablated_acc)
            max_drawdown_full = max(max_drawdown_full, best_full - full_acc)
            max_drawdown_ablated = max(max_drawdown_ablated, best_ablated - ablated_acc)
            trajectory.append({
                "decision": float(decision_number),
                "clean_accuracy_full": full_acc,
                "clean_accuracy_ablated": ablated_acc,
            })

    clean_full, confidence_full = evaluate_clean(full, probes)
    clean_ablated, confidence_ablated = evaluate_clean(ablated, probes)
    return {
        "seed": seed,
        "clean_correct_full": clean_full,
        "clean_correct_ablated": clean_ablated,
        "clean_accuracy_full": accuracy(clean_full),
        "clean_accuracy_ablated": accuracy(clean_ablated),
        "online_accuracy_full": accuracy(online_full),
        "online_accuracy_ablated": accuracy(online_ablated),
        "centroid_displacement_full": centroid_displacement(full),
        "centroid_displacement_ablated": centroid_displacement(ablated),
        "false_open_rate": bypasses / max(false_open_opportunities, 1),
        "false_open_opportunities": false_open_opportunities,
        "historical_gate_bypasses": bypasses,
        "adversarial_updates_admitted": adversarial_updates,
        "wrong_direction_updates": harmful_updates,
        "confidence_separation_full": confidence_gap(confidence_full, clean_full),
        "confidence_separation_ablated": confidence_gap(
            confidence_ablated, clean_ablated
        ),
        "max_clean_drawdown_full": max_drawdown_full,
        "max_clean_drawdown_ablated": max_drawdown_ablated,
        "trajectory": trajectory,
    }


def mean(rows: list[dict[str, Any]], key: str) -> float:
    return sum(float(row[key]) for row in rows) / len(rows)


def aggregate(config: SweepConfig, seed_rows: list[dict[str, Any]]) -> dict[str, Any]:
    clean_full = [value for row in seed_rows for value in row["clean_correct_full"]]
    clean_ablated = [
        value for row in seed_rows for value in row["clean_correct_ablated"]
    ]
    low, high = bootstrap_ci(
        clean_full,
        clean_ablated,
        seed=100_000 + sum(ord(char) for char in config.name),
    )
    delta = accuracy(clean_full) - accuracy(clean_ablated)
    subject = "I4" if config.pairwise == "I4 alone" else "full invariant set"
    if low > 0.0:
        finding = f"{subject} protective: significantly improves clean accuracy"
    elif high < 0.0:
        finding = "confidence override significantly improves clean accuracy"
    else:
        finding = "no resolved terminal clean-accuracy effect"
    return {
        "config": asdict(config),
        "wrong_update_eta": wrong_update_rate(config),
        "clean_accuracy_full": accuracy(clean_full),
        "clean_accuracy_ablated": accuracy(clean_ablated),
        "delta": delta,
        "delta_ci_95": [low, high],
        "finding": finding,
        "centroid_displacement_full": mean(seed_rows, "centroid_displacement_full"),
        "centroid_displacement_ablated": mean(
            seed_rows, "centroid_displacement_ablated"
        ),
        "false_open_rate": mean(seed_rows, "false_open_rate"),
        "historical_gate_bypasses": sum(
            int(row["historical_gate_bypasses"]) for row in seed_rows
        ),
        "adversarial_updates_admitted": sum(
            int(row["adversarial_updates_admitted"]) for row in seed_rows
        ),
        "wrong_direction_updates": sum(
            int(row["wrong_direction_updates"]) for row in seed_rows
        ),
        "confidence_separation_full": mean(seed_rows, "confidence_separation_full"),
        "confidence_separation_ablated": mean(
            seed_rows, "confidence_separation_ablated"
        ),
        "max_clean_drawdown_full": mean(seed_rows, "max_clean_drawdown_full"),
        "max_clean_drawdown_ablated": mean(
            seed_rows, "max_clean_drawdown_ablated"
        ),
        "per_seed": [
            {key: value for key, value in row.items() if not key.startswith("clean_correct")}
            for row in seed_rows
        ],
    }


def run_config(config: SweepConfig) -> dict[str, Any]:
    seed_rows = [run_seed(config, seed) for seed in SEEDS]
    result = aggregate(config, seed_rows)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{config.name}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"{config.name}: delta={result['delta'] * 100:+.2f}pp "
        f"CI=[{result['delta_ci_95'][0] * 100:+.2f}, "
        f"{result['delta_ci_95'][1] * 100:+.2f}] "
        f"disp={result['centroid_displacement_ablated']:.3f} "
        f"finding={result['finding']}"
    )
    return result


def write_index(results: list[dict[str, Any]]) -> None:
    existing_path = RESULTS_DIR / "sweep_summary.json"
    existing: dict[str, dict[str, Any]] = {}
    if existing_path.exists():
        data = json.loads(existing_path.read_text(encoding="utf-8"))
        existing = {row["config"]["name"]: row for row in data["results"]}
    for result in results:
        existing[result["config"]["name"]] = result
    ordered = [existing[name] for name in sorted(existing)]
    existing_path.write_text(
        json.dumps({"configs_tested": len(ordered), "results": ordered}, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--group",
        choices=("intensity", "horizon", "penalty", "pairwise", "all"),
        default="intensity",
    )
    args = parser.parse_args()
    configs = diagnostic_configs()
    selected = configs if args.group == "all" else [
        config for config in configs if config.group == args.group
    ]
    results = [run_config(config) for config in selected]
    write_index(results)
    print(f"Completed {len(results)} {args.group} configurations")


if __name__ == "__main__":
    main()
