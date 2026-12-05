"""Shared, reproducible active-learning loop for the standalone JM engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Literal

import numpy as np

from jm_core import DomainConfig, JudgmentMemoryEngine


Strategy = Literal["random", "uncertainty", "centroid_distance"]


@dataclass(frozen=True)
class LabeledItem:
    text: str
    factors: dict[str, float]
    action: str
    category: str = "text_classification"


@dataclass(frozen=True)
class RoundResult:
    round_num: int
    n_labeled_total: int
    accuracy: float
    alpha: float
    gate_status: str


@dataclass(frozen=True)
class ExperimentResult:
    strategy: Strategy
    seed: int
    rounds: list[RoundResult]
    labels_to_target: int | None
    final_accuracy: float

    def to_dict(self) -> dict:
        return asdict(self)


def make_engine(
    actions: list[str], domain_id: str = "active_learning", *,
    factors: list[str] | None = None, categories: list[str] | None = None,
) -> JudgmentMemoryEngine:
    config = DomainConfig(
        domain_id=domain_id,
        name="News classification",
        factors=factors or ["text_length", "word_count", "avg_word_length", "uppercase_ratio", "digit_ratio", "punctuation_density"],
        categories=categories or ["text_classification"],
        actions=actions,
    )
    return JudgmentMemoryEngine(config)


def _matrix(items: list[LabeledItem], factors: list[str]) -> np.ndarray:
    return np.asarray([[item.factors[name] for name in factors] for item in items], dtype=float)


def compute_centroid_distances(engine: JudgmentMemoryEngine, items: list[LabeledItem]) -> np.ndarray:
    """Distance to the nearest action centroid in each item's category."""
    if not items:
        return np.empty(0, dtype=float)
    matrix = _matrix(items, engine.config.factors)
    result = np.full(len(items), math.sqrt(engine.config.n_factors), dtype=float)
    for category in {item.category for item in items}:
        positions = np.asarray([i for i, item in enumerate(items) if item.category == category])
        centroids = [engine.centroids[f"{category}|{action}"] for action in engine.config.actions if f"{category}|{action}" in engine.centroids]
        if centroids:
            distances = np.linalg.norm(matrix[positions, None, :] - np.asarray(centroids)[None, :, :], axis=2)
            result[positions] = distances.min(axis=1)
    return result


def compute_uncertainty(predictions: np.ndarray) -> np.ndarray:
    """Shannon entropy over classifier probabilities, high for ambiguous items."""
    probabilities = np.asarray(predictions, dtype=float)
    if probabilities.ndim != 2:
        raise ValueError("predictions must have shape (items, actions)")
    if np.any(probabilities < 0) or not np.all(np.isfinite(probabilities)):
        raise ValueError("predictions must contain finite nonnegative probabilities")
    totals = probabilities.sum(axis=1, keepdims=True)
    if np.any(totals <= 0):
        raise ValueError("each prediction must have positive mass")
    p = probabilities / totals
    return -(np.where(p > 0, p * np.log(np.maximum(p, 1e-300)), 0)).sum(axis=1)


def knn_probabilities(
    labeled: list[LabeledItem], candidates: list[LabeledItem], actions: list[str], factors: list[str], k: int = 5,
) -> np.ndarray:
    """Unweighted k-NN vote probabilities, computed in bounded chunks."""
    if not candidates:
        return np.empty((0, len(actions)), dtype=float)
    if not labeled:
        return np.full((len(candidates), len(actions)), 1 / len(actions), dtype=float)
    train = _matrix(labeled, factors)
    query = _matrix(candidates, factors)
    action_index = {action: i for i, action in enumerate(actions)}
    classes = np.asarray([action_index[item.action] for item in labeled])
    neighbors = min(k, len(labeled))
    probabilities = np.empty((len(candidates), len(actions)), dtype=float)
    for start in range(0, len(candidates), 512):
        chunk = query[start:start + 512]
        squared = ((chunk[:, None, :] - train[None, :, :]) ** 2).sum(axis=2)
        indices = np.argpartition(squared, neighbors - 1, axis=1)[:, :neighbors]
        votes = classes[indices]
        probabilities[start:start + len(chunk)] = np.stack([(votes == i).mean(axis=1) for i in range(len(actions))], axis=1)
    return probabilities


def teach(engine: JudgmentMemoryEngine, items: list[LabeledItem]) -> None:
    for item in items:
        scored = engine.score(item.factors, item.category)
        engine.learn(scored.decision_id, item.action, confirmed=scored.recommended_action == item.action)


def heldout_accuracy(engine: JudgmentMemoryEngine, test_items: list[LabeledItem]) -> float:
    """Equivalent nearest-centroid action to score_readonly, without mutations."""
    if not test_items:
        raise ValueError("test set cannot be empty")
    matrix = _matrix(test_items, engine.config.factors)
    correct = 0
    for category in {item.category for item in test_items}:
        positions = np.asarray([i for i, item in enumerate(test_items) if item.category == category])
        centroids = np.asarray([engine.centroids[f"{category}|{action}"] for action in engine.config.actions])
        distances = ((matrix[positions, None, :] - centroids[None, :, :]) ** 2).sum(axis=2)
        predicted = np.asarray(engine.config.actions)[distances.argmin(axis=1)]
        correct += sum(predicted == np.asarray([test_items[i].action for i in positions]))
    return correct / len(test_items)


def _snapshot(engine: JudgmentMemoryEngine, test_items: list[LabeledItem], round_num: int, total: int) -> RoundResult:
    diagnostics = engine.diagnostics()
    return RoundResult(round_num, total, heldout_accuracy(engine, test_items), diagnostics["conservation"]["alpha"], diagnostics["gate_status"])


def run_active_learning_experiment(
    pool: list[LabeledItem], test_items: list[LabeledItem], strategy: Strategy, *, seed: int,
    seed_size: int = 50, rounds: int = 10, batch_size: int = 50, target: float = 0.85,
    max_labels: int | None = None,
) -> ExperimentResult:
    if strategy not in ("random", "uncertainty", "centroid_distance"):
        raise ValueError(f"unknown selection strategy: {strategy}")
    if not pool or seed_size > len(pool) or seed_size < 1 or batch_size < 1:
        raise ValueError("invalid pool, seed size, or batch size")
    actions = sorted({item.action for item in pool + test_items})
    factors = list(pool[0].factors)
    categories = sorted({item.category for item in pool + test_items})
    engine = make_engine(actions, factors=factors, categories=categories)
    rng = np.random.default_rng(seed)
    permutation = rng.permutation(len(pool))
    selected = permutation[:seed_size].tolist()
    remaining = permutation[seed_size:].tolist()
    teach(engine, [pool[i] for i in selected])
    snapshots = [_snapshot(engine, test_items, 0, len(selected))]
    for round_num in range(1, rounds + 1):
        if not remaining:
            break
        n = min(batch_size, len(remaining))
        if max_labels is not None:
            n = min(n, max_labels - len(selected))
        if n <= 0:
            break
        if strategy == "random":
            chosen = rng.choice(len(remaining), size=n, replace=False)
        else:
            candidates = [pool[i] for i in remaining]
            if strategy == "uncertainty":
                probabilities = knn_probabilities([pool[i] for i in selected], candidates, actions, engine.config.factors)
                values = compute_uncertainty(probabilities)
            else:
                values = compute_centroid_distances(engine, candidates)
            # A stable permutation breaks equal-score ties without favoring pool order.
            tie_order = rng.permutation(len(remaining))
            chosen = tie_order[np.argsort(values[tie_order], kind="stable")[-n:]]
        chosen_set = set(int(i) for i in chosen)
        batch = [remaining[i] for i in chosen]
        selected.extend(batch)
        remaining = [index for i, index in enumerate(remaining) if i not in chosen_set]
        teach(engine, [pool[i] for i in batch])
        snapshots.append(_snapshot(engine, test_items, round_num, len(selected)))
    reached = next((row.n_labeled_total for row in snapshots if row.accuracy >= target), None)
    return ExperimentResult(strategy, seed, snapshots, reached, snapshots[-1].accuracy)
