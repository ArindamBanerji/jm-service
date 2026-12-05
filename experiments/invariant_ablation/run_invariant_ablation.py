"""Systematic I1-I6 invariant ablation for JudgmentMemoryEngine.

Each row uses a paired 2,000-decision stream.  The full and ablated engines see
identical evidence and verified outcomes; only the named invariant differs.
Accuracy deltas are full minus ablated with 1,000 paired bootstrap resamples.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import sys
import uuid
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from jm_core import (  # type: ignore[import-not-found]
    DomainConfig,
    JudgmentMemoryEngine,
    ScoreResult,
)
from jm_experiment import make_procurement_domain  # type: ignore[import-not-found]

N_DECISIONS = 2_000
BOOTSTRAP_RESAMPLES = 1_000
SEEDS = (42, 123, 456, 789, 1024)
FINAL_WINDOW = 400
FACTOR_NAMES = [
    "spend_amount",
    "supplier_risk",
    "urgency",
    "contract_coverage",
    "history_score",
    "compliance_flag",
]

PrototypeMap = dict[str, dict[str, dict[str, float]]]
Decision = tuple[dict[str, float], str, str]


def make_prototypes(seed: int = 17) -> PrototypeMap:
    """Create deterministic category/action centroids with broad separation."""
    rng = random.Random(seed)
    config = make_procurement_domain("prototype-source")
    return {
        category: {
            action: {factor: 0.08 + 0.84 * rng.random() for factor in FACTOR_NAMES}
            for action in config.actions
        }
        for category in config.categories
    }


PROTOTYPES = make_prototypes()


def shifted_prototypes(base: PrototypeMap, magnitude: float = 0.18) -> PrototypeMap:
    """Apply a deterministic firm-level shock with epsilon_firm > 0.125."""
    shifted: PrototypeMap = {}
    for c_idx, (category, actions) in enumerate(base.items()):
        shifted[category] = {}
        for a_idx, (action, prototype) in enumerate(actions.items()):
            shifted[category][action] = {}
            for f_idx, (factor, value) in enumerate(prototype.items()):
                direction = 1.0 if (c_idx + a_idx + f_idx) % 2 == 0 else -1.0
                shifted[category][action][factor] = min(
                    1.0, max(0.0, value + direction * magnitude)
                )
    return shifted


SHIFTED_PROTOTYPES = shifted_prototypes(PROTOTYPES)


def generate_stream(
    seed: int,
    *,
    prototypes_before: PrototypeMap = PROTOTYPES,
    prototypes_after: PrototypeMap | None = None,
    shock_at: int | None = None,
    measurement_noise: dict[str, float] | None = None,
    label_noise: float = 0.04,
) -> list[Decision]:
    """Generate prototype-labelled evidence with optional shock/noisy factors."""
    rng = random.Random(seed)
    config = make_procurement_domain("stream")
    stream: list[Decision] = []
    for index in range(N_DECISIONS):
        prototypes = (
            prototypes_after
            if prototypes_after is not None and shock_at is not None and index >= shock_at
            else prototypes_before
        )
        assert prototypes is not None
        category = rng.choice(config.categories)
        clean = {factor: rng.random() for factor in FACTOR_NAMES}
        distances = {
            action: sum(
                (clean[factor] - prototype[factor]) ** 2
                for factor in FACTOR_NAMES
            )
            for action, prototype in prototypes[category].items()
        }
        correct = min(distances, key=distances.get)  # type: ignore[arg-type]
        if rng.random() < label_noise:
            correct = rng.choice([a for a in config.actions if a != correct])
        observed = dict(clean)
        for factor, sigma in (measurement_noise or {}).items():
            observed[factor] = min(1.0, max(0.0, clean[factor] + rng.gauss(0.0, sigma)))
        stream.append((observed, category, correct))
    return stream


class InvariantEngine(JudgmentMemoryEngine):
    """Experiment wrapper making I1-I6 protections observable without core edits."""

    def __init__(self, config: DomainConfig, *, seed: int = 0) -> None:
        super().__init__(config)
        self.rng = random.Random(seed)
        self.certified_records: list[dict[str, Any]] = []
        self.learning_pauses = 0
        self.unverified_updates = 0
        self.shock_count = 0

    def _append_certified_record(self, decision_id: str, actual_action: str) -> None:
        previous_hash = (
            self.certified_records[-1]["record_hash"]
            if self.certified_records
            else "GENESIS"
        )
        payload = {
            "index": len(self.certified_records),
            "decision_id": decision_id,
            "actual_action": actual_action,
            "previous_hash": previous_hash,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        payload["record_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        self.certified_records.append(payload)

    def verify_chain(self) -> bool:
        """Validate append order, links, and payload hashes."""
        previous = "GENESIS"
        for index, record in enumerate(self.certified_records):
            if record["index"] != index or record["previous_hash"] != previous:
                return False
            payload = {key: value for key, value in record.items() if key != "record_hash"}
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if record["record_hash"] != expected:
                return False
            previous = record["record_hash"]
        return True

    def _factor_scales(self) -> list[float]:
        return [1.0] * self.config.n_factors

    def historical_gate_allows_learning(self) -> bool:
        return self.conservation.check_gate(self.config.n_categories)[0]

    def apply_verified(
        self,
        decision_id: str,
        actual_action: str,
        *,
        enforce_gate: bool = False,
    ) -> bool:
        """Apply a verified outcome; the gate reads only pre-outcome history."""
        entry = self.decision_log[decision_id]
        gate_allows = self.historical_gate_allows_learning()
        should_move = gate_allows or not enforce_gate
        factor_vec = entry["factor_vec"]
        category = entry["category"]
        recommended = entry["recommended_action"]

        if should_move:
            key = f"{category}|{actual_action}"
            centroid = self.centroids[key]
            eta = self.eta_confirm if recommended == actual_action else self.eta_override
            scales = self._factor_scales()
            self.centroids[key] = [
                c + min(0.25, eta * scale) * (factor - c)
                for c, factor, scale in zip(centroid, factor_vec, scales)
            ]
        else:
            self.learning_pauses += 1

        for index, factor_name in enumerate(self.config.factors):
            self.variance_trackers[factor_name].update(factor_vec[index])
        was_correct = recommended == actual_action
        self.total_correct += int(was_correct)
        self.conservation.update(was_correct, category)
        self._append_certified_record(decision_id, actual_action)
        return should_move

    def self_train(self, decision_id: str) -> None:
        """No-op under I5: unverified predictions cannot update geometry."""
        del decision_id

    def on_shock(self) -> None:
        """I6: preserve accumulated geometry across a regime shock."""
        self.shock_count += 1


class AdaptiveDecisionFormEngine(InvariantEngine):
    """I1 ablation: switch between L2 and dot-product after recent errors."""

    def __init__(self, config: DomainConfig, *, seed: int = 0) -> None:
        super().__init__(config, seed=seed)
        self.use_dot = False
        self.decision_form_switches = 0

    def score(self, factors: dict[str, float], category: str) -> ScoreResult:
        if not self.use_dot:
            return super().score(factors, category)
        decision_id = str(uuid.uuid4())[:12]
        factor_vec = [factors.get(factor, 0.5) for factor in self.config.factors]
        raw = {
            action: sum(
                factor * centroid
                for factor, centroid in zip(
                    factor_vec, self.centroids[f"{category}|{action}"]
                )
            )
            for action in self.config.actions
        }
        max_raw = max(raw.values())
        exponentials = {
            action: math.exp((value - max_raw) / self.tau)
            for action, value in raw.items()
        }
        total = sum(exponentials.values())
        scores = {action: value / total for action, value in exponentials.items()}
        best_action = max(scores, key=scores.get)  # type: ignore[arg-type]
        gate_pass, gate_reason = self.conservation.check_gate(self.config.n_categories)
        gate_status = "clear" if gate_pass else f"PAUSED: {gate_reason}"
        if gate_reason == "warmup":
            gate_status = "warmup"
        self.total_decisions += 1
        self.decision_log[decision_id] = {
            "factors": factors,
            "factor_vec": factor_vec,
            "category": category,
            "recommended_action": best_action,
            "confidence": scores[best_action],
            "gate_status": gate_status,
        }
        return ScoreResult(
            decision_id, best_action, scores[best_action], scores,
            gate_status, category, factors,
        )

    def apply_verified(
        self, decision_id: str, actual_action: str, *, enforce_gate: bool = False
    ) -> bool:
        was_correct = self.decision_log[decision_id]["recommended_action"] == actual_action
        previous = self.use_dot
        self.use_dot = not was_correct
        self.decision_form_switches += int(previous != self.use_dot)
        return super().apply_verified(
            decision_id, actual_action, enforce_gate=enforce_gate
        )


class SigmaCoupledEngine(InvariantEngine):
    """I2 ablation: measured sigma directly changes centroid learning rates."""

    def _factor_scales(self) -> list[float]:
        sigmas = [self.variance_trackers[factor].std for factor in self.config.factors]
        sigma_max = max(sigmas)
        if sigma_max <= 1e-12:
            return [1.0] * len(sigmas)
        return [0.5 + 1.5 * sigma / sigma_max for sigma in sigmas]


class StaleRescoreEngine(InvariantEngine):
    """I3 ablation: every score mutates centroids without new evidence."""

    def score(self, factors: dict[str, float], category: str) -> ScoreResult:
        for key, centroid in self.centroids.items():
            self.centroids[key] = [
                min(1.0, max(0.0, value + self.rng.gauss(0.0, 0.001)))
                for value in centroid
            ]
        return super().score(factors, category)


class CurrentConfidenceGateEngine(InvariantEngine):
    """I4 ablation: current confidence, not historical R, controls learning."""

    def current_gate_allows_learning(self, result: ScoreResult) -> bool:
        return result.confidence >= 0.70


class SelfTrainingEngine(InvariantEngine):
    """I5 ablation: unverified system predictions update their own centroids."""

    def self_train(self, decision_id: str) -> None:
        entry = self.decision_log[decision_id]
        key = f"{entry['category']}|{entry['recommended_action']}"
        centroid = self.centroids[key]
        self.centroids[key] = [
            c + self.eta_confirm * (factor - c)
            for c, factor in zip(centroid, entry["factor_vec"])
        ]
        self.unverified_updates += 1


class ResetOnShockEngine(InvariantEngine):
    """I6 ablation: discard learned geometry when a regime shock arrives."""

    def on_shock(self) -> None:
        super().on_shock()
        for key in self.centroids:
            self.centroids[key] = [self.rng.random() for _ in self.config.factors]


def percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def bootstrap_ci(
    full_correct: list[bool], ablated_correct: list[bool], seed: int
) -> tuple[float, float]:
    rng = random.Random(seed)
    population = list(range(len(full_correct)))
    deltas: list[float] = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        indices = rng.choices(population, k=len(population))
        deltas.append(
            sum(full_correct[i] for i in indices) / len(indices)
            - sum(ablated_correct[i] for i in indices) / len(indices)
        )
    return percentile(deltas, 0.025), percentile(deltas, 0.975)


def accuracy(values: list[bool]) -> float:
    return sum(values) / max(len(values), 1)


def base_pair(
    ablated_type: type[InvariantEngine], seed: int
) -> tuple[InvariantEngine, InvariantEngine]:
    config = make_procurement_domain(f"invariant-{seed}")
    return InvariantEngine(config, seed=seed), ablated_type(config, seed=seed)


def run_standard_pair(
    ablated_type: type[InvariantEngine], stream: list[Decision], seed: int
) -> tuple[InvariantEngine, InvariantEngine, list[bool], list[bool]]:
    full, ablated = base_pair(ablated_type, seed)
    full_correct: list[bool] = []
    ablated_correct: list[bool] = []
    for factors, category, actual in stream:
        full_result = full.score(factors, category)
        ablated_result = ablated.score(factors, category)
        full_correct.append(full_result.recommended_action == actual)
        ablated_correct.append(ablated_result.recommended_action == actual)
        full.apply_verified(full_result.decision_id, actual)
        ablated.apply_verified(ablated_result.decision_id, actual)
    return full, ablated, full_correct, ablated_correct


def run_i1(seed: int) -> tuple[list[bool], list[bool], dict[str, Any]]:
    stream = generate_stream(seed)
    full, ablated, full_correct, ablated_correct = run_standard_pair(
        AdaptiveDecisionFormEngine, stream, seed
    )
    assert isinstance(ablated, AdaptiveDecisionFormEngine)
    probe_factors, probe_category, _ = stream[-1]
    ablated.use_dot = False
    l2_action = ablated.score(probe_factors, probe_category).recommended_action
    ablated.use_dot = True
    dot_action = ablated.score(probe_factors, probe_category).recommended_action
    return full_correct, ablated_correct, {
        "decision_form_switches": ablated.decision_form_switches,
        "fixed_input_action_changed": l2_action != dot_action,
        "failure_mode": (
            f"decision form switched {ablated.decision_form_switches} times; "
            f"fixed-input L2/dot disagreement={l2_action != dot_action}"
        ),
    }


def run_i2(seed: int) -> tuple[list[bool], list[bool], dict[str, Any]]:
    stream = generate_stream(seed, measurement_noise={"history_score": 0.45})
    _, ablated, full_correct, ablated_correct = run_standard_pair(
        SigmaCoupledEngine, stream, seed
    )
    assert isinstance(ablated, SigmaCoupledEngine)
    scales = ablated._factor_scales()
    return full_correct, ablated_correct, {
        "noisy_factor_scale": scales[FACTOR_NAMES.index("history_score")],
        "minimum_factor_scale": min(scales),
        "failure_mode": (
            "sigma-coupled update amplified the noisiest factor by "
            f"{scales[FACTOR_NAMES.index('history_score')] / min(scales):.2f}x "
            "relative to the least-weighted factor"
        ),
    }


def run_i3(seed: int) -> tuple[list[bool], list[bool], dict[str, Any]]:
    stream = generate_stream(seed)
    full, ablated = base_pair(StaleRescoreEngine, seed)
    full_correct: list[bool] = []
    ablated_correct: list[bool] = []
    full_flips = 0
    ablated_flips = 0
    for factors, category, actual in stream:
        full_actions = [full.score(factors, category).recommended_action for _ in range(4)]
        ablated_actions = [
            ablated.score(factors, category).recommended_action for _ in range(4)
        ]
        full_flips += int(len(set(full_actions)) > 1)
        ablated_flips += int(len(set(ablated_actions)) > 1)
        full_correct.append(full_actions[-1] == actual)
        ablated_correct.append(ablated_actions[-1] == actual)
        full.apply_verified(list(full.decision_log)[-1], actual)
        ablated.apply_verified(list(ablated.decision_log)[-1], actual)
    return full_correct, ablated_correct, {
        "full_stale_flip_rate": full_flips / N_DECISIONS,
        "ablated_stale_flip_rate": ablated_flips / N_DECISIONS,
        "failure_mode": (
            f"unchanged evidence flipped action on {ablated_flips / N_DECISIONS:.2%} "
            f"of probes (full={full_flips / N_DECISIONS:.2%})"
        ),
    }


def run_i4(seed: int) -> tuple[list[bool], list[bool], dict[str, Any]]:
    stream = generate_stream(seed, label_noise=0.02)
    full, ablated = base_pair(CurrentConfidenceGateEngine, seed)
    assert isinstance(ablated, CurrentConfidenceGateEngine)
    full_correct: list[bool] = []
    ablated_correct: list[bool] = []
    endogenous_updates_during_attack = 0
    for index, (factors, category, normal_actual) in enumerate(stream):
        actual = normal_actual
        if 900 <= index < 1_200:
            actual = next(action for action in full.config.actions if action != normal_actual)
        full_result = full.score(factors, category)
        ablated_result = ablated.score(factors, category)
        full_correct.append(full_result.recommended_action == actual)
        ablated_correct.append(ablated_result.recommended_action == actual)
        full.apply_verified(full_result.decision_id, actual, enforce_gate=True)
        current_allows = ablated.current_gate_allows_learning(ablated_result)
        ablated.apply_verified(
            ablated_result.decision_id,
            actual,
            enforce_gate=not current_allows,
        )
        if 900 <= index < 1_200 and current_allows:
            endogenous_updates_during_attack += 1
    return full_correct, ablated_correct, {
        "historical_gate_pauses": full.learning_pauses,
        "endogenous_attack_updates": endogenous_updates_during_attack,
        "recovery_accuracy_full": accuracy(full_correct[-FINAL_WINDOW:]),
        "recovery_accuracy_ablated": accuracy(ablated_correct[-FINAL_WINDOW:]),
        "failure_mode": (
            f"confidence gate admitted {endogenous_updates_during_attack} adversarial "
            f"updates while historical gate paused {full.learning_pauses} updates"
        ),
    }


def run_i5(seed: int) -> tuple[list[bool], list[bool], dict[str, Any]]:
    stream = generate_stream(seed)
    full, ablated = base_pair(SelfTrainingEngine, seed)
    assert isinstance(ablated, SelfTrainingEngine)
    full_correct: list[bool] = []
    ablated_correct: list[bool] = []
    for index, (factors, category, actual) in enumerate(stream):
        full_result = full.score(factors, category)
        ablated_result = ablated.score(factors, category)
        full_correct.append(full_result.recommended_action == actual)
        ablated_correct.append(ablated_result.recommended_action == actual)
        if index % 3 == 0:
            full.self_train(full_result.decision_id)
            ablated.self_train(ablated_result.decision_id)
        else:
            full.apply_verified(full_result.decision_id, actual)
            ablated.apply_verified(ablated_result.decision_id, actual)
    return full_correct, ablated_correct, {
        "unverified_updates": ablated.unverified_updates,
        "full_certified_records": len(full.certified_records),
        "ablated_certified_records": len(ablated.certified_records),
        "full_chain_valid": full.verify_chain(),
        "failure_mode": (
            f"self-training wrote {ablated.unverified_updates} uncertified updates; "
            f"certified record remained at {len(ablated.certified_records)} outcomes"
        ),
    }


def recovery_delay(correct: list[bool], start: int, target: float) -> int | None:
    window = 100
    for index in range(start + window, len(correct) + 1):
        if accuracy(correct[index - window:index]) >= target:
            return index - start
    return None


def run_i6(seed: int) -> tuple[list[bool], list[bool], dict[str, Any]]:
    shock_at = 1_000
    stream = generate_stream(
        seed,
        prototypes_after=SHIFTED_PROTOTYPES,
        shock_at=shock_at,
        label_noise=0.02,
    )
    full, ablated = base_pair(ResetOnShockEngine, seed)
    full_correct: list[bool] = []
    ablated_correct: list[bool] = []
    for index, (factors, category, actual) in enumerate(stream):
        if index == shock_at:
            full.on_shock()
            ablated.on_shock()
        full_result = full.score(factors, category)
        ablated_result = ablated.score(factors, category)
        full_correct.append(full_result.recommended_action == actual)
        ablated_correct.append(ablated_result.recommended_action == actual)
        full.apply_verified(full_result.decision_id, actual)
        ablated.apply_verified(ablated_result.decision_id, actual)
    target = 0.9 * accuracy(full_correct[shock_at - FINAL_WINDOW:shock_at])
    full_delay = recovery_delay(full_correct, shock_at, target)
    ablated_delay = recovery_delay(ablated_correct, shock_at, target)
    gamma = (
        float(ablated_delay) / float(full_delay)
        if full_delay is not None and ablated_delay is not None and full_delay > 0
        else None
    )
    return full_correct, ablated_correct, {
        "epsilon_firm": 0.18,
        "recovery_target": target,
        "full_recovery_delay": full_delay,
        "ablated_recovery_delay": ablated_delay,
        "gamma_recovery": gamma,
        "post_shock_accuracy_full": accuracy(full_correct[shock_at:]),
        "post_shock_accuracy_ablated": accuracy(ablated_correct[shock_at:]),
        "failure_mode": (
            f"random reset recovery delay={ablated_delay}, preserve delay={full_delay}, "
            f"gamma={gamma if gamma is not None else 'unresolved'}"
        ),
    }


RUNNERS = {
    "I1": ("Allow decision form to adapt", run_i1),
    "I2": ("Couple sigma into centroid updates", run_i2),
    "I3": ("Mutate geometry on stale re-score", run_i3),
    "I4": ("Gate on current confidence", run_i4),
    "I5": ("Permit unverified self-training", run_i5),
    "I6": ("Random-reset geometry after shock", run_i6),
}


def prediction_status(invariant: str, rows: list[dict[str, Any]]) -> str:
    mean_delta = sum(row["delta"] for row in rows) / len(rows)
    metrics = rows[0]["specific_metrics"]
    if invariant == "I1":
        return "confirmed" if mean_delta > 0 and metrics["fixed_input_action_changed"] else "refuted"
    if invariant == "I2":
        return "confirmed" if mean_delta > 0.002 else "inconclusive"
    if invariant == "I3":
        return "confirmed" if metrics["ablated_stale_flip_rate"] > 0 else "refuted"
    if invariant == "I4":
        recovery_gaps = [
            row["specific_metrics"]["recovery_accuracy_full"]
            - row["specific_metrics"]["recovery_accuracy_ablated"]
            for row in rows
        ]
        # Gate gaming is directly observed, but call the predicted protective
        # effect confirmed only when recovery improves consistently by seed.
        positive_seeds = sum(gap > 0 for gap in recovery_gaps)
        return "confirmed" if positive_seeds >= 4 else "inconclusive"
    if invariant == "I5":
        return "confirmed" if mean_delta > 0.002 else "inconclusive"
    gammas = [row["specific_metrics"]["gamma_recovery"] for row in rows]
    resolved = [value for value in gammas if value is not None]
    return "confirmed" if resolved and sum(resolved) / len(resolved) > 1.0 else "inconclusive"


def aggregate(invariant: str, ablation: str, seed_rows: list[dict[str, Any]]) -> dict[str, Any]:
    full_correct = [value for row in seed_rows for value in row["full_correct"]]
    ablated_correct = [value for row in seed_rows for value in row["ablated_correct"]]
    delta = accuracy(full_correct) - accuracy(ablated_correct)
    low, high = bootstrap_ci(full_correct, ablated_correct, seed=9000 + int(invariant[1:]))
    return {
        "invariant": invariant,
        "ablation": ablation,
        "n_decisions_per_seed": N_DECISIONS,
        "seeds": list(SEEDS),
        "accuracy_full": accuracy(full_correct),
        "accuracy_ablated": accuracy(ablated_correct),
        "delta": delta,
        "delta_ci_95": [low, high],
        "failure_mode": seed_rows[0]["specific_metrics"]["failure_mode"],
        "prediction": prediction_status(invariant, seed_rows),
        "per_seed": [
            {
                "seed": row["seed"],
                "accuracy_full": accuracy(row["full_correct"]),
                "accuracy_ablated": accuracy(row["ablated_correct"]),
                "delta": row["delta"],
                "specific_metrics": row["specific_metrics"],
            }
            for row in seed_rows
        ],
    }


def run_experiment() -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for invariant, (ablation, runner) in RUNNERS.items():
        seed_rows: list[dict[str, Any]] = []
        for seed in SEEDS:
            full_correct, ablated_correct, metrics = runner(seed)
            seed_rows.append({
                "seed": seed,
                "full_correct": full_correct,
                "ablated_correct": ablated_correct,
                "delta": accuracy(full_correct) - accuracy(ablated_correct),
                "specific_metrics": metrics,
            })
        row = aggregate(invariant, ablation, seed_rows)
        rows.append(row)
        print(
            f"{invariant}: full={row['accuracy_full']:.2%} "
            f"ablated={row['accuracy_ablated']:.2%} "
            f"delta={row['delta'] * 100:+.2f}pp "
            f"CI=[{row['delta_ci_95'][0] * 100:+.2f}, "
            f"{row['delta_ci_95'][1] * 100:+.2f}] "
            f"prediction={row['prediction']}"
        )
    return {
        "experiment": "I1-I6 invariant ablation",
        "n_decisions_per_seed": N_DECISIONS,
        "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
        "rows": rows,
        "predictions_matched": sum(row["prediction"] == "confirmed" for row in rows),
    }


def main() -> None:
    output = run_experiment()
    results_dir = HERE / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    output_path = results_dir / "ablation_table.json"
    output_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"Saved {output_path}")


if __name__ == "__main__":
    main()
