"""E-JM-8: online head-to-head comparison of centroid and retrieval memory."""

from __future__ import annotations

import math
import os
import random
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jm_core import JudgmentMemoryEngine, DomainConfig
from jm_experiment import make_procurement_domain

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


N_DECISIONS = 2000
SEED = 42
KNN_K = 5
KNN_MEMORY_CAP = 200
ROLLING_WINDOW = 50
BOOTSTRAP_RESAMPLES = 1000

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


@dataclass(frozen=True)
class MemoryChunk:
    factor_vector: list[float]
    category: str
    action: str


class KNNMemory:
    """Category-filtered, distance-weighted k-NN with FIFO eviction."""

    def __init__(
        self,
        actions: list[str],
        rng: random.Random,
        *,
        k: int = KNN_K,
        memory_cap: int = KNN_MEMORY_CAP,
    ) -> None:
        self.actions = list(actions)
        self.rng = rng
        self.k = k
        self.memory_cap = memory_cap
        self.chunks: list[MemoryChunk] = []
        self.eviction_count = 0

    @staticmethod
    def _distance(left: list[float], right: list[float]) -> float:
        return math.sqrt(sum((a - b) ** 2 for a, b in zip(left, right)))

    def score(self, factors: dict[str, float], category: str) -> str:
        query = [factors[name] for name in FACTOR_NAMES]
        candidates = [chunk for chunk in self.chunks if chunk.category == category]
        if not candidates:
            return self.rng.choice(self.actions)

        nearest = sorted(
            candidates,
            key=lambda chunk: self._distance(query, chunk.factor_vector),
        )[: self.k]
        votes = {action: 0.0 for action in self.actions}
        for chunk in nearest:
            distance = self._distance(query, chunk.factor_vector)
            votes[chunk.action] += 1.0 / (distance + 1e-8)
        return max(self.actions, key=lambda action: votes[action])

    def learn(
        self,
        factors: dict[str, float],
        category: str,
        correct_action: str,
    ) -> None:
        if len(self.chunks) == self.memory_cap:
            self.chunks.pop(0)
            self.eviction_count += 1
        vector = [factors[name] for name in FACTOR_NAMES]
        self.chunks.append(MemoryChunk(vector, category, correct_action))


def rolling_accuracy(correctness: list[bool], window: int) -> list[float]:
    if len(correctness) < window:
        return []
    running = sum(correctness[:window])
    values = [running / window]
    for index in range(window, len(correctness)):
        running += int(correctness[index]) - int(correctness[index - window])
        values.append(running / window)
    return values


def percentile(sorted_values: list[float], probability: float) -> float:
    position = probability * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] * (1.0 - fraction) + sorted_values[upper] * fraction


def bootstrap_accuracy_ci(correctness: list[bool]) -> tuple[float, float]:
    boot_rng = random.Random(SEED + 1)
    population = list(range(len(correctness)))
    estimates: list[float] = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        indices = boot_rng.choices(population, k=len(population))
        estimates.append(sum(correctness[index] for index in indices) / len(indices))
    estimates.sort()
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def bootstrap_gap_ci(
    jm_correctness: list[bool], knn_correctness: list[bool]
) -> tuple[float, float]:
    boot_rng = random.Random(SEED + 1)
    population = list(range(len(jm_correctness)))
    estimates: list[float] = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        indices = boot_rng.choices(population, k=len(population))
        jm_accuracy = sum(jm_correctness[index] for index in indices) / len(indices)
        knn_accuracy = sum(knn_correctness[index] for index in indices) / len(indices)
        estimates.append(jm_accuracy - knn_accuracy)
    estimates.sort()
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def find_crossover(jm_rolling: list[float], knn_rolling: list[float]) -> int | None:
    sustain = 50
    for start in range(0, len(jm_rolling) - sustain + 1):
        if all(
            jm_rolling[index] - knn_rolling[index] >= 0.02
            for index in range(start, start + sustain)
        ):
            return start + ROLLING_WINDOW
    return None


def action_accuracy(
    correctness: list[bool], actual_actions: list[str], action: str
) -> float:
    matches = [
        correct for correct, actual in zip(correctness, actual_actions)
        if actual == action
    ]
    return sum(matches) / len(matches) if matches else 0.0


def main() -> None:
    config: DomainConfig = make_procurement_domain("e-jm-8-v5")
    seed_rng = random.Random(SEED)
    stream: list[tuple[dict[str, float], str, str]] = []
    for _ in range(N_DECISIONS):
        category = seed_rng.choice(config.categories)
        factors, correct_action = generate_decision_v3(category, seed_rng)
        stream.append((factors, category, correct_action))

    jm = JudgmentMemoryEngine(config)
    knn = KNNMemory(config.actions, random.Random(SEED + 2))
    jm_correctness: list[bool] = []
    knn_correctness: list[bool] = []
    actual_actions: list[str] = []
    gate_fire_count = 0

    for factors, category, correct_action in stream:
        jm_result = jm.score(factors, category)
        knn_action = knn.score(factors, category)
        jm_correct = jm_result.recommended_action == correct_action
        knn_correct = knn_action == correct_action
        jm_correctness.append(jm_correct)
        knn_correctness.append(knn_correct)
        actual_actions.append(correct_action)
        if jm_result.gate_status.startswith("PAUSED:"):
            gate_fire_count += 1
        jm.learn(jm_result.decision_id, correct_action, confirmed=jm_correct)
        knn.learn(factors, category, correct_action)

    jm_rolling = rolling_accuracy(jm_correctness, ROLLING_WINDOW)
    knn_rolling = rolling_accuracy(knn_correctness, ROLLING_WINDOW)
    trajectory_x = list(range(ROLLING_WINDOW, N_DECISIONS + 1))
    crossover = find_crossover(jm_rolling, knn_rolling)

    jm_overall = sum(jm_correctness) / N_DECISIONS
    knn_overall = sum(knn_correctness) / N_DECISIONS
    final_gap = jm_overall - knn_overall
    gap_low, gap_high = bootstrap_gap_ci(jm_correctness, knn_correctness)
    jm_low, jm_high = bootstrap_accuracy_ci(jm_correctness)
    knn_low, knn_high = bootstrap_accuracy_ci(knn_correctness)

    action_order = ["approve", "escalate", "reject", "hold"]
    jm_by_action = [action_accuracy(jm_correctness, actual_actions, action) for action in action_order]
    knn_by_action = [action_accuracy(knn_correctness, actual_actions, action) for action in action_order]

    plt.style.use("default")
    figure, axis = plt.subplots(figsize=(10, 5.5), facecolor="white")
    axis.set_facecolor("white")
    jm_rolling_pct = [value * 100 for value in jm_rolling]
    knn_rolling_pct = [value * 100 for value in knn_rolling]
    axis.plot(trajectory_x, jm_rolling_pct, color="#2563eb", linewidth=1.8,
              label="JM (centroid)")
    axis.plot(trajectory_x, knn_rolling_pct, color="#ea580c", linewidth=1.8,
              linestyle="--", label="k-NN (retrieval)")
    axis.axvline(KNN_MEMORY_CAP, color="#737373", linestyle="--", linewidth=1.3,
                 label="k-NN memory full")
    if crossover is not None:
        axis.axvline(crossover, color="#16a34a", linestyle=":", linewidth=1.8,
                     label=f"Sustained crossover (N={crossover})")
        after_crossover = [
            decision >= crossover and jm_value > knn_value
            for decision, jm_value, knn_value
            in zip(trajectory_x, jm_rolling_pct, knn_rolling_pct)
        ]
        axis.fill_between(
            trajectory_x,
            jm_rolling_pct,
            knn_rolling_pct,
            where=after_crossover,
            color="#2563eb",
            alpha=0.08,
            interpolate=True,
        )
    axis.annotate(
        f"Final gap: {final_gap * 100:+.1f}pp "
        f"[{gap_low * 100:+.1f}, {gap_high * 100:+.1f}]",
        xy=(0.98, 0.96),
        xycoords="axes fraction",
        ha="right",
        va="top",
        fontsize=11,
        bbox={"boxstyle": "round,pad=0.4", "facecolor": "#eff6ff", "edgecolor": "#bfdbfe"},
    )
    axis.set_xlabel("Decisions seen", fontsize=12)
    axis.set_ylabel(f"Rolling accuracy (%, window={ROLLING_WINDOW})", fontsize=12)
    axis.set_title("Centroid vs Retrieval Memory: Rolling Accuracy",
                   fontsize=14, fontweight="bold")
    axis.set_ylim(20, 100)
    axis.tick_params(axis="both", labelsize=11)
    axis.grid(axis="both", color="#d4d4d4", alpha=0.25, linewidth=0.8)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    axis.legend(loc="upper left", fontsize=10, frameon=False)
    plt.tight_layout()
    plt.savefig(os.path.join(os.path.dirname(__file__), "e_jm_8_trajectory.png"), dpi=150)
    plt.close()

    action_results = {
        action: (jm_accuracy, knn_accuracy)
        for action, jm_accuracy, knn_accuracy
        in zip(action_order, jm_by_action, knn_by_action)
    }
    chart_actions = ["approve", "hold", "reject", "escalate"]
    labels = ["Overall", "Approve", "Hold", "Reject", "Escalate"]
    jm_values = [jm_overall * 100, *[action_results[action][0] * 100 for action in chart_actions]]
    knn_values = [knn_overall * 100, *[action_results[action][1] * 100 for action in chart_actions]]
    positions = list(range(len(labels)))
    width = 0.35
    figure, axis = plt.subplots(figsize=(9, 5.5), facecolor="white")
    axis.set_facecolor("white")
    jm_bars = axis.bar([position - width / 2 for position in positions], jm_values, width,
                       color="#2563eb", label="JM (centroid)")
    knn_bars = axis.bar([position + width / 2 for position in positions], knn_values, width,
                        color="#ea580c", label="k-NN (retrieval)")
    axis.errorbar(
        [-width / 2, width / 2],
        [jm_overall * 100, knn_overall * 100],
        yerr=[
            [(jm_overall - jm_low) * 100, (knn_overall - knn_low) * 100],
            [(jm_high - jm_overall) * 100, (knn_high - knn_overall) * 100],
        ],
        fmt="none",
        color="black",
        capsize=6,
        linewidth=1.5,
    )
    axis.bar_label(jm_bars, fmt="%.1f%%", padding=3, fontsize=9)
    axis.bar_label(knn_bars, fmt="%.1f%%", padding=3, fontsize=9)
    axis.annotate(
        f"{final_gap * 100:+.1f}pp\n95% CI [{gap_low * 100:+.1f}, {gap_high * 100:+.1f}]",
        xy=(0, max(jm_values[0], knn_values[0]) + 1.5),
        xytext=(0.65, 93),
        textcoords="data",
        ha="center",
        va="center",
        fontsize=10,
        arrowprops={"arrowstyle": "->", "color": "#525252", "lw": 1},
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "#f5f5f5", "edgecolor": "#d4d4d4"},
    )
    axis.set_xticks(positions, labels)
    axis.set_xlabel("Ground-truth action", fontsize=12)
    axis.set_ylabel("Accuracy (%)", fontsize=12)
    axis.set_title("Accuracy by Action Type", fontsize=14, fontweight="bold")
    axis.set_ylim(40, 100)
    axis.tick_params(axis="both", labelsize=11)
    axis.grid(axis="y", color="#d4d4d4", alpha=0.2, linewidth=0.8)
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    axis.legend(loc="upper right", fontsize=10, frameon=False)
    plt.tight_layout()
    plt.savefig(
        os.path.join(os.path.dirname(__file__), "e_jm_8_final_comparison.png"),
        dpi=150,
    )
    plt.close()

    category_counts = {
        category: sum(chunk.category == category for chunk in knn.chunks)
        for category in config.categories
    }
    average_chunks = sum(category_counts.values()) / len(category_counts)

    print("E-JM-8: JM vs k-NN Head-to-Head v5")
    print(f"Shared stream: {len(stream)} decisions, seed={SEED}, score-before-learn")
    print(f"Crossover point: {crossover if crossover is not None else 'no sustained crossover'}")
    print(
        f"Final accuracy gap (JM - k-NN): {final_gap * 100:+.2f} pp "
        f"[95% CI {gap_low * 100:+.2f}, {gap_high * 100:+.2f}]"
    )
    print("Per-action accuracy:")
    print(f"  {'Action':10s} {'JM':>8s} {'k-NN':>8s}")
    for action, jm_accuracy, knn_accuracy in zip(action_order, jm_by_action, knn_by_action):
        print(f"  {action:10s} {jm_accuracy:8.3f} {knn_accuracy:8.3f}")
    print(f"k-NN FIFO evictions: {knn.eviction_count}")
    print(f"k-NN average chunks per category: {average_chunks:.2f}")
    print(f"k-NN chunks by category: {category_counts}")
    print(f"JM conservation gate fire count: {gate_fire_count}")


if __name__ == "__main__":
    main()
