"""Shared CPU-only fixtures for the extraction corruption experiments."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from gae.calibration import conservation_status
from gae.profile_scorer import ProfileScorer

CATEGORIES = 3
ACTIONS = 4
FACTORS = 5
DECISIONS = 500
ACTION_NAMES = [f"action_{index}" for index in range(ACTIONS)]


@dataclass(frozen=True)
class DecisionBatch:
    factors: np.ndarray
    categories: np.ndarray
    actions: np.ndarray


def initial_centroids(seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    values = rng.uniform(0.15, 0.85, size=(CATEGORIES, ACTIONS, FACTORS))
    return np.asarray(values, dtype=np.float64)


def build_batch(seed: int = 42, count: int = DECISIONS) -> DecisionBatch:
    rng = np.random.default_rng(seed)
    centroids = initial_centroids(seed)
    categories = rng.integers(0, CATEGORIES, size=count)
    actions = rng.integers(0, ACTIONS, size=count)
    noise = rng.normal(0.0, 0.035, size=(count, FACTORS))
    factors = np.clip(centroids[categories, actions] + noise, 0.0, 1.0)
    return DecisionBatch(factors=factors, categories=categories, actions=actions)


def make_scorer() -> ProfileScorer:
    return ProfileScorer(
        mu=initial_centroids(),
        actions=ACTION_NAMES,
        categories=[f"category_{index}" for index in range(CATEGORIES)],
        eta_override=0.02,
        auto_pause_on_amber=False,
    )


def evaluate(
    batch: DecisionBatch,
    factor_fn: Callable[[int, np.ndarray], np.ndarray],
    category_fn: Callable[[int, int], int] | None = None,
    scorer: ProfileScorer | None = None,
) -> dict[str, object]:
    model = scorer or make_scorer()
    correct = 0
    statuses: list[str] = []
    rolling: list[bool] = []
    saw_green = False
    gate_closes = False
    for index, (factors, true_category, true_action) in enumerate(
        zip(batch.factors, batch.categories, batch.actions, strict=True)
    ):
        category = int(true_category) if category_fn is None else category_fn(index, int(true_category))
        observed = factor_fn(index, np.asarray(factors, dtype=np.float64))
        result = model.score(observed, category)
        is_correct = result.action_index == int(true_action)
        correct += int(is_correct)
        rolling.append(is_correct)
        if len(rolling) > 50:
            rolling.pop(0)
        model.update(
            observed,
            category,
            result.action_index,
            is_correct,
            gt_action_index=int(true_action),
            confidence=result.confidence,
        )
        check = conservation_status(
            verified_count=index + 1,
            correct_count=correct,
            total_decisions=index + 1,
            penalty_ratio=5.0,
            window=400,
            categories_with_data=CATEGORIES,
            total_categories=CATEGORIES,
        )
        model.set_conservation_status(check.status)
        statuses.append(check.status)
        if check.status == "GREEN":
            saw_green = True
        elif saw_green and check.status in {"AMBER", "RED"}:
            gate_closes = True
    accuracy = correct / len(batch.factors)
    return {
        "scorer": model,
        "accuracy": accuracy,
        "correct": correct,
        "statuses": statuses,
        "gate_closes": gate_closes,
        "rolling_accuracy": rolling,
    }


def centroid_drift(model: ProfileScorer, reference: np.ndarray) -> float:
    return float(np.linalg.norm(np.asarray(model.centroids) - reference))


def recovery_decisions(
    model: ProfileScorer,
    batch: DecisionBatch,
    target_accuracy: float,
) -> int | None:
    rolling: list[bool] = []
    for index, (factors, category, action) in enumerate(
        zip(batch.factors, batch.categories, batch.actions, strict=True), start=1
    ):
        result = model.score(factors, int(category))
        is_correct = result.action_index == int(action)
        rolling.append(is_correct)
        if len(rolling) > 50:
            rolling.pop(0)
        model.update(factors, int(category), result.action_index, is_correct,
                     gt_action_index=int(action), confidence=result.confidence)
        if len(rolling) == 50 and sum(rolling) / 50 >= target_accuracy:
            return index
    return None
