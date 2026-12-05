"""E-JM v5 parameter sweep for prototype noise and k-NN memory capacity."""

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


SEED = 42
N_DECISIONS = 1000
KNN_K = 5
ROLLING_WINDOW = 50
NOISE_VALUES = [0.00, 0.05, 0.10, 0.15, 0.20, 0.30]
KNN_CAPS = [50, 100, 200, 500, 1000]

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

    def __init__(self, actions: list[str], rng: random.Random, *, memory_cap: int) -> None:
        self.actions = list(actions)
        self.rng = rng
        self.memory_cap = memory_cap
        self.chunks: list[MemoryChunk] = []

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
        )[:KNN_K]
        votes = {action: 0.0 for action in self.actions}
        for chunk in nearest:
            distance = self._distance(query, chunk.factor_vector)
            votes[chunk.action] += 1.0 / (distance + 1e-8)
        return max(self.actions, key=lambda action: votes[action])

    def learn(self, factors: dict[str, float], category: str, action: str) -> None:
        if len(self.chunks) == self.memory_cap:
            self.chunks.pop(0)
        vector = [factors[name] for name in FACTOR_NAMES]
        self.chunks.append(MemoryChunk(vector, category, action))


@dataclass(frozen=True)
class SweepResult:
    noise: float
    cap: int
    jm_accuracy: float
    knn_accuracy: float
    gap_pp: float
    late_gap_pp: float
    crossover: int | None


def rolling_accuracy(correctness: list[bool]) -> list[float]:
    running = sum(correctness[:ROLLING_WINDOW])
    values = [running / ROLLING_WINDOW]
    for index in range(ROLLING_WINDOW, len(correctness)):
        running += int(correctness[index]) - int(correctness[index - ROLLING_WINDOW])
        values.append(running / ROLLING_WINDOW)
    return values


def find_crossover(jm_correctness: list[bool], knn_correctness: list[bool]) -> int | None:
    jm_rolling = rolling_accuracy(jm_correctness)
    knn_rolling = rolling_accuracy(knn_correctness)
    sustain = 50
    for start in range(len(jm_rolling) - sustain + 1):
        if all(
            jm_rolling[index] - knn_rolling[index] >= 0.02
            for index in range(start, start + sustain)
        ):
            return start + ROLLING_WINDOW
    return None


def run_operating_point(config: DomainConfig, noise: float, cap: int) -> SweepResult:
    global DECISION_NOISE_STD
    DECISION_NOISE_STD = noise
    seed_rng = random.Random(SEED)
    stream: list[tuple[dict[str, float], str, str]] = []
    for _ in range(N_DECISIONS):
        category = seed_rng.choice(config.categories)
        factors, action = generate_decision_v3(category, seed_rng)
        stream.append((factors, category, action))

    jm = JudgmentMemoryEngine(config)
    knn = KNNMemory(config.actions, random.Random(SEED + 2), memory_cap=cap)
    jm_correctness: list[bool] = []
    knn_correctness: list[bool] = []
    for factors, category, action in stream:
        jm_result = jm.score(factors, category)
        knn_action = knn.score(factors, category)
        jm_correct = jm_result.recommended_action == action
        jm_correctness.append(jm_correct)
        knn_correctness.append(knn_action == action)
        jm.learn(jm_result.decision_id, action, confirmed=jm_correct)
        knn.learn(factors, category, action)

    jm_accuracy = sum(jm_correctness) / N_DECISIONS
    knn_accuracy = sum(knn_correctness) / N_DECISIONS
    late_jm = sum(jm_correctness[-300:]) / 300
    late_knn = sum(knn_correctness[-300:]) / 300
    return SweepResult(
        noise=noise,
        cap=cap,
        jm_accuracy=jm_accuracy,
        knn_accuracy=knn_accuracy,
        gap_pp=(jm_accuracy - knn_accuracy) * 100,
        late_gap_pp=(late_jm - late_knn) * 100,
        crossover=find_crossover(jm_correctness, knn_correctness),
    )


def main() -> None:
    config: DomainConfig = make_procurement_domain("e-jm-param-sweep-v5")
    results = [
        run_operating_point(config, noise, cap)
        for noise in NOISE_VALUES
        for cap in KNN_CAPS
    ]

    print("E-JM Parameter Sweep v5")
    print("noise | cap  | JM%   | kNN%  | gap pp | late gap | crossover")
    print("------+------|-------|-------|--------|----------|----------")
    for result in results:
        crossover = str(result.crossover) if result.crossover is not None else "none"
        print(
            f"{result.noise:5.2f} | {result.cap:4d} | "
            f"{result.jm_accuracy * 100:5.1f} | {result.knn_accuracy * 100:5.1f} | "
            f"{result.gap_pp:+6.1f} | {result.late_gap_pp:+8.1f} | {crossover}"
        )

    eligible = [result for result in results if result.jm_accuracy > 0.50]
    recommended = max(eligible, key=lambda result: result.gap_pp) if eligible else None
    if recommended is None:
        print("Recommended operating point: none (JM did not exceed 50% accuracy)")
    else:
        print(
            "Recommended operating point: "
            f"noise={recommended.noise:.2f}, cap={recommended.cap}, "
            f"gap={recommended.gap_pp:+.2f} pp, JM={recommended.jm_accuracy * 100:.2f}%"
        )

    gaps = [
        [next(result.gap_pp for result in results if result.noise == noise and result.cap == cap)
         for cap in KNN_CAPS]
        for noise in NOISE_VALUES
    ]
    maximum = max(abs(gap) for row in gaps for gap in row)
    color_limit = max(maximum, 1.0)
    plt.style.use("default")
    figure, axis = plt.subplots(figsize=(9, 5.5), facecolor="white")
    axis.set_facecolor("white")
    image = axis.imshow(gaps, cmap="RdBu", vmin=-color_limit, vmax=color_limit,
                        aspect="auto", origin="lower")
    axis.set_xticks(range(len(KNN_CAPS)), [str(cap) for cap in KNN_CAPS])
    axis.set_yticks(range(len(NOISE_VALUES)), [f"{noise:.2f}" for noise in NOISE_VALUES])
    axis.set_xlabel("k-NN memory cap", fontsize=12)
    axis.set_ylabel("Decision noise σ", fontsize=12)
    axis.set_title("Centroid Advantage: Noise × k-NN Memory Cap",
                   fontsize=14, fontweight="bold")
    text_threshold = color_limit * 0.5
    for row_index, row in enumerate(gaps):
        for column_index, gap in enumerate(row):
            axis.text(column_index, row_index, f"{gap:+.1f}", ha="center", va="center",
                      color="white" if abs(gap) >= text_threshold else "black",
                      fontsize=10, fontweight="bold")
    operating_row = NOISE_VALUES.index(0.10)
    operating_column = KNN_CAPS.index(200)
    axis.add_patch(
        plt.Rectangle(
            (operating_column - 0.5, operating_row - 0.5),
            1,
            1,
            fill=False,
            edgecolor="black",
            linewidth=3,
        )
    )
    colorbar = figure.colorbar(image, ax=axis)
    colorbar.set_label("JM − kNN gap (pp)", fontsize=12)
    colorbar.ax.tick_params(labelsize=11)
    axis.tick_params(axis="both", labelsize=11)
    plt.tight_layout()
    plt.savefig(os.path.join(os.path.dirname(__file__), "e_jm_param_sweep_heatmap.png"), dpi=150)
    plt.close()


if __name__ == "__main__":
    main()
