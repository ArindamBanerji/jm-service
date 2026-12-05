"""E-JM-9: ablation-effect confidence intervals as sample size grows."""

from __future__ import annotations

import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jm_core import JudgmentMemoryEngine, DomainConfig
from jm_experiment import make_procurement_domain

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


N_DECISIONS = 2000
SEED = 42
CHECKPOINTS = [12, 25, 50, 100, 200, 500, 1000, 2000]
BOOTSTRAP_RESAMPLES = 1000
ABLATED_FACTORS = ["contract_coverage", "supplier_risk"]

FACTOR_NAMES = ["spend_amount", "supplier_risk", "urgency",
                "contract_coverage", "history_score", "compliance_flag"]

def make_prototypes(seed: int = 42) -> dict[str, dict[str, dict[str, float]]]:
    """Generate deterministic category-specific prototypes."""
    rng = random.Random(seed)
    cats = ["invoice", "purchase_order", "contract_renewal", "new_supplier"]
    actions = ["approve", "hold", "reject", "escalate"]
    protos: dict[str, dict[str, dict[str, float]]] = {}
    for cat in cats:
        protos[cat] = {}
        for act in actions:
            protos[cat][act] = {f: rng.random() for f in FACTOR_NAMES}
    return protos


PROTOS = make_prototypes(seed=42)  # fixed across all experiments

DECISION_NOISE_STD = 0.10  # noise on squared distance


def generate_decision_v3(
    category: str,
    seed_rng: random.Random,
) -> tuple[dict[str, float], str]:
    """Generate decision: correct action = nearest prototype + noise."""
    factors = {f: seed_rng.random() for f in FACTOR_NAMES}
    dists = {}
    for action, proto in PROTOS[category].items():
        sq_dist = sum((factors[f] - proto[f]) ** 2 for f in FACTOR_NAMES)
        dists[action] = sq_dist + seed_rng.gauss(0, DECISION_NOISE_STD)
    return factors, min(dists, key=dists.get)  # type: ignore[arg-type]


def percentile(sorted_values: list[float], probability: float) -> float:
    position = probability * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def bootstrap_delta_ci(
    full_correct: list[bool], ablated_correct: list[bool]
) -> tuple[float, float]:
    sample_size = len(full_correct)
    boot_rng = random.Random(SEED + 1)
    population = list(range(sample_size))
    boot_deltas: list[float] = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        indices = boot_rng.choices(population, k=sample_size)
        boot_full = sum(full_correct[index] for index in indices) / sample_size
        boot_ablated = sum(ablated_correct[index] for index in indices) / sample_size
        boot_deltas.append(boot_full - boot_ablated)
    boot_deltas.sort()
    return percentile(boot_deltas, 0.025), percentile(boot_deltas, 0.975)


def evaluate_checkpoint(
    stream: list[tuple[dict[str, float], str, str]],
    sample_size: int,
    full_config: DomainConfig,
    ablated_config: DomainConfig,
) -> tuple[float, float, float]:
    full_engine = JudgmentMemoryEngine(full_config)
    ablated_engine = JudgmentMemoryEngine(ablated_config)
    full_correct: list[bool] = []
    ablated_correct: list[bool] = []

    for factors, category, correct_action in stream[:sample_size]:
        ablated_factors = {name: factors[name] for name in ablated_config.factors}
        full_result = full_engine.score(factors, category)
        ablated_result = ablated_engine.score(ablated_factors, category)
        full_was_correct = full_result.recommended_action == correct_action
        ablated_was_correct = ablated_result.recommended_action == correct_action
        full_correct.append(full_was_correct)
        ablated_correct.append(ablated_was_correct)
        full_engine.learn(full_result.decision_id, correct_action, confirmed=full_was_correct)
        ablated_engine.learn(
            ablated_result.decision_id,
            correct_action,
            confirmed=ablated_was_correct,
        )

    effect = sum(full_correct) / sample_size - sum(ablated_correct) / sample_size
    low, high = bootstrap_delta_ci(full_correct, ablated_correct)
    return effect, low, high


def main() -> None:
    full_config: DomainConfig = make_procurement_domain("e-jm-9-v5-full")
    ablated_config = DomainConfig(
        domain_id="e-jm-9-v5-ablated",
        name="Procurement Decisions — projected prototype ablation",
        factors=[factor for factor in full_config.factors if factor not in ABLATED_FACTORS],
        categories=list(full_config.categories),
        actions=list(full_config.actions),
    )

    seed_rng = random.Random(SEED)
    stream: list[tuple[dict[str, float], str, str]] = []
    for _ in range(N_DECISIONS):
        category = seed_rng.choice(full_config.categories)
        factors, correct_action = generate_decision_v3(category, seed_rng)
        stream.append((factors, category, correct_action))

    effects: list[float] = []
    lows: list[float] = []
    highs: list[float] = []
    widths: list[float] = []
    for checkpoint in CHECKPOINTS:
        effect, low, high = evaluate_checkpoint(
            stream, checkpoint, full_config, ablated_config
        )
        effects.append(effect)
        lows.append(low)
        highs.append(high)
        widths.append(high - low)

    excludes_zero = [low > 0.0 for low in lows]
    excluding_checkpoints = [
        checkpoint for checkpoint, excludes in zip(CHECKPOINTS, excludes_zero) if excludes
    ]
    smallest_excluding = min(excluding_checkpoints) if excluding_checkpoints else None
    violations = [
        (previous_n, current_n, previous_width, current_width)
        for previous_n, current_n, previous_width, current_width
        in zip(CHECKPOINTS, CHECKPOINTS[1:], widths, widths[1:])
        if current_width > previous_width + 1e-12
    ]
    ci_monotonic = len(violations) == 0

    effects_pp = [effect * 100 for effect in effects]
    lows_pp = [low * 100 for low in lows]
    highs_pp = [high * 100 for high in highs]
    lower_errors = [effect - low for effect, low in zip(effects_pp, lows_pp)]
    upper_errors = [high - effect for effect, high in zip(effects_pp, highs_pp)]
    initial_half_width = widths[1] * 50
    reference = [
        initial_half_width * math.sqrt(CHECKPOINTS[1] / checkpoint)
        for checkpoint in CHECKPOINTS
    ]

    plt.style.use("default")
    figure, axis = plt.subplots(figsize=(10, 5.5), facecolor="white")
    axis.set_facecolor("white")
    axis.errorbar(
        CHECKPOINTS,
        effects_pp,
        yerr=[lower_errors, upper_errors],
        fmt="none",
        ecolor="#2563eb",
        capsize=5,
        linewidth=1.5,
        label="95% bootstrap CI",
    )
    axis.plot(CHECKPOINTS, effects_pp, color="#2563eb", linewidth=1.2, alpha=0.4)
    for checkpoint, effect, excludes in zip(CHECKPOINTS, effects_pp, excludes_zero):
        axis.scatter(
            checkpoint,
            effect,
            s=70,
            facecolors="#2563eb" if excludes else "white",
            edgecolors="#2563eb",
            linewidths=2,
            zorder=3,
        )
    axis.plot(
        CHECKPOINTS,
        reference,
        color="gray",
        linestyle="--",
        linewidth=1.3,
        label=r"$1/\sqrt{N}$ reference envelope",
    )
    axis.plot(CHECKPOINTS, [-value for value in reference], color="gray",
              linestyle="--", linewidth=1.3)
    axis.axhline(0.0, color="#737373", linestyle="--", linewidth=1.2)
    if smallest_excluding is not None:
        axis.axvline(
            smallest_excluding,
            color="#dc2626",
            linestyle="--",
            linewidth=1.5,
            label=f"CI resolves (N={smallest_excluding})",
        )
    axis.annotate(
        f"Final effect: {effects_pp[-1]:+.1f}pp\n"
        f"95% CI [{lows_pp[-1]:+.1f}, {highs_pp[-1]:+.1f}]",
        xy=(CHECKPOINTS[-1], effects_pp[-1]),
        xytext=(-145, 18),
        textcoords="offset points",
        fontsize=10,
        ha="left",
        va="bottom",
        arrowprops={"arrowstyle": "->", "color": "#525252", "lw": 1},
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "#eff6ff", "edgecolor": "#bfdbfe"},
    )
    axis.set_xscale("log")
    axis.set_xticks(CHECKPOINTS, [str(checkpoint) for checkpoint in CHECKPOINTS])
    axis.set_xlabel("Sample size N (log scale)", fontsize=12)
    axis.set_ylabel("Effect size: full − ablated accuracy (pp)", fontsize=12)
    axis.set_title("Ablation Effect Stability vs Sample Size",
                   fontsize=14, fontweight="bold")
    axis.tick_params(axis="both", labelsize=11)
    axis.grid(axis="both", color="#d4d4d4", alpha=0.25, linewidth=0.8)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    axis.legend(loc="upper left", fontsize=10, frameon=False)
    plt.tight_layout()
    plt.savefig(os.path.join(os.path.dirname(__file__), "e_jm_9_ci_vs_n.png"), dpi=150)
    plt.close()

    print("E-JM-9: Ablation CI Width vs Sample Size v5")
    print(f"Shared stream: {len(stream)} decisions, seed={SEED}")
    print(f"Ablated factors: {ABLATED_FACTORS}")
    print("N    | Effect (pp) | CI low  | CI high | CI width | Excludes zero?")
    print("-----+-------------+---------+---------+----------+---------------")
    for checkpoint, effect, low, high, width, excludes in zip(
        CHECKPOINTS, effects, lows, highs, widths, excludes_zero
    ):
        print(
            f"{checkpoint:4d} | {effect * 100:+11.2f} | {low * 100:+7.2f} | "
            f"{high * 100:+7.2f} | {width * 100:8.2f} | "
            f"{'yes' if excludes else 'no'}"
        )
    print(
        "Smallest N where CI lower bound > 0: "
        f"{smallest_excluding if smallest_excluding is not None else 'none'}"
    )
    print(
        f"Final effect at N=2000: {effects[-1] * 100:+.2f} pp "
        f"[95% CI {lows[-1] * 100:+.2f}, {highs[-1] * 100:+.2f}]"
    )
    print(f"CI widths monotonically decreasing: {'yes' if ci_monotonic else 'no'}")
    print(f"CI-width violations: {len(violations)}")
    for previous_n, current_n, previous_width, current_width in violations:
        print(
            f"  N={previous_n}->{current_n}: "
            f"{previous_width * 100:.2f}->{current_width * 100:.2f} pp"
        )


if __name__ == "__main__":
    main()
