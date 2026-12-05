"""Deterministic operating-envelope sweeps for active learning and transfer."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path

import numpy as np

from experiments.active_learning_harness import LabeledItem, Strategy, run_active_learning_experiment
from experiments.exp_dlj_02_transfer import measure_variant, train_source


RESULTS = Path(__file__).parent / "results"
SEEDS = [42, 123, 456]
STRATEGIES: tuple[Strategy, ...] = ("random", "uncertainty", "centroid_distance")


@dataclass(frozen=True)
class SweepConfig:
    n_factors: int = 6
    noise_level: float = 0.0
    n_categories: int = 4
    items_per_round: int = 50
    pool_size: int = 5000
    n_actions: int = 4


def similarity_rule_shifts(n_categories: int, target_similarity: float) -> dict[str, int]:
    """Retain the first fraction of category rules; rotate all remaining rules."""
    if n_categories < 1 or not 0 <= target_similarity <= 1:
        raise ValueError("invalid category count or similarity")
    retained = round(n_categories * target_similarity)
    return {f"category_{i}": 0 if i < retained else 1 for i in range(n_categories)}


def _base_action(values: np.ndarray, n_actions: int) -> int:
    bins = math.ceil(math.sqrt(n_actions))
    row = min(int(values[0] * bins), bins - 1)
    column = min(int(values[1] * bins), bins - 1)
    return (row * bins + column) % n_actions


def generate_synthetic_data(
    n_items: int, n_factors: int, n_categories: int, n_actions: int,
    noise: float, seed: int, *, test_size: int = 250,
    rule_shifts: dict[str, int] | None = None,
) -> tuple[list[LabeledItem], list[LabeledItem], list[str], list[str], list[str]]:
    """Create category-conditioned quadrant decisions; flip only training truth."""
    if (n_items < 1 or n_factors < 2 or n_categories < 1 or n_actions < 2 or
            test_size < 0 or not 0 <= noise <= 1):
        raise ValueError("invalid synthetic data dimensions or noise")
    factor_names = [f"factor_{i}" for i in range(n_factors)]
    category_names = [f"category_{i}" for i in range(n_categories)]
    action_names = [f"action_{i}" for i in range(n_actions)]
    shifts = rule_shifts or {}
    if any(key not in category_names or not 0 <= value < n_actions for key, value in shifts.items()):
        raise ValueError("invalid category rule shift")
    rng = np.random.default_rng(seed)
    flip_rng = np.random.default_rng(seed + 1_000_003)
    total = n_items + test_size
    rows: list[LabeledItem] = []
    for i in range(total):
        category_index = i % n_categories
        category = category_names[category_index]
        latent_action = int(rng.integers(0, n_actions))
        bins = math.ceil(math.sqrt(n_actions))
        centers = np.asarray([(latent_action // bins + 0.5) / bins,
                              (latent_action % bins + 0.5) / bins])
        values = rng.uniform(0, 1, n_factors)
        values[:2] = np.clip(centers + rng.normal(0, 0.11, 2), 0, 1)
        action_index = (_base_action(values, n_actions) + category_index + shifts.get(category, 0)) % n_actions
        if i < n_items and flip_rng.random() < noise:
            action_index = (action_index + int(flip_rng.integers(1, n_actions))) % n_actions
        rows.append(LabeledItem(
            text=f"synthetic item {i} in {category}",
            factors={name: float(value) for name, value in zip(factor_names, values)},
            action=action_names[action_index], category=category))
    pool = rows[:n_items]
    test = rows[n_items:]
    pool = [pool[int(index)] for index in rng.permutation(len(pool))]
    return pool, test, factor_names, category_names, action_names


def _mean_reached(values: list[int | None]) -> float | None:
    if not values or any(value is None for value in values):
        return None
    return float(np.mean([value for value in values if value is not None]))


def run_dlj_01_cell(
    config: SweepConfig, *, seeds: list[int] | None = None,
    max_labels: int = 500, test_size: int = 250,
) -> dict:
    seeds = SEEDS if seeds is None else seeds
    if not seeds or max_labels < 1:
        raise ValueError("seeds and label budget must be positive")
    seed_size = min(50, config.pool_size, max_labels)
    rounds = math.ceil(max(0, max_labels - seed_size) / config.items_per_round)
    run_rows: list[dict] = []
    for seed in seeds:
        pool, test, _, _, _ = generate_synthetic_data(
            config.pool_size, config.n_factors, config.n_categories, config.n_actions,
            config.noise_level, seed, test_size=test_size)
        outcomes = {
            strategy: run_active_learning_experiment(
                pool, test, strategy, seed=seed, seed_size=seed_size, rounds=rounds,
                batch_size=config.items_per_round, target=0.85, max_labels=max_labels)
            for strategy in STRATEGIES
        }
        run_rows.append({
            "seed": seed,
            "labels_to_85pct": {strategy: outcome.labels_to_target for strategy, outcome in outcomes.items()},
            "final_accuracy": {strategy: outcome.final_accuracy for strategy, outcome in outcomes.items()},
        })
    labels = {strategy: _mean_reached([row["labels_to_85pct"][strategy] for row in run_rows]) for strategy in STRATEGIES}
    accuracy = {strategy: float(np.mean([row["final_accuracy"][strategy] for row in run_rows])) for strategy in STRATEGIES}
    centroid = labels["centroid_distance"]
    uncertainty = labels["uncertainty"]
    return {
        "config": asdict(config), "seeds": seeds, "per_seed": run_rows,
        "labels_to_85pct": labels, "final_accuracy": accuracy,
        "centroid_advantage_pp": (accuracy["centroid_distance"] - accuracy["uncertainty"]) * 100,
        "centroid_speedup": uncertainty / centroid if uncertainty is not None and centroid is not None and centroid > 0 else None,
    }


def run_dlj_02_cell(
    *, source_size: int = 3000, target_similarity: float = 1.0,
    n_factors: int = 6, n_categories: int = 4, seeds: list[int] | None = None,
    max_labels: int = 500, target_pool_size: int = 1000, test_size: int = 250,
) -> dict:
    seeds = SEEDS if seeds is None else seeds
    if not seeds or source_size < 1:
        raise ValueError("seeds and source size must be positive")
    shifts = similarity_rule_shifts(n_categories, target_similarity)
    run_rows: list[dict] = []
    for seed in seeds:
        source, _, _, _, _ = generate_synthetic_data(source_size, n_factors, n_categories, 4, 0, seed, test_size=0)
        target_pool, target_test, _, _, _ = generate_synthetic_data(
            target_pool_size, n_factors, n_categories, 4, 0, seed + 100_000,
            test_size=test_size, rule_shifts=shifts)
        engine = train_source(source)
        centroids = engine.export_state()["centroids"]
        cold = measure_variant(target_pool, target_test, seed=seed, max_labels=max_labels)
        transfer = measure_variant(target_pool, target_test, seed=seed, max_labels=max_labels,
                                   transferred_centroids=centroids)
        run_rows.append({
            "seed": seed, "cold_labels_to_80pct": cold["labels_to_target"],
            "transfer_labels_to_80pct": transfer["labels_to_target"],
            "cold_final_accuracy": cold["final_accuracy"],
            "transfer_final_accuracy": transfer["final_accuracy"],
            "cold_initial_accuracy": cold["trajectory"][0]["accuracy"],
            "transfer_initial_accuracy": transfer["trajectory"][0]["accuracy"],
        })
    cold_mean = _mean_reached([row["cold_labels_to_80pct"] for row in run_rows])
    transfer_mean = _mean_reached([row["transfer_labels_to_80pct"] for row in run_rows])
    # Unreached runs are right-censored. The cap gives a conservative plotted
    # estimate; the exact means above stay null, and the cell is flagged.
    cap = max_labels + 25
    cold_capped = float(np.mean([cap if row["cold_labels_to_80pct"] is None
                                 else row["cold_labels_to_80pct"] for row in run_rows]))
    transfer_capped = float(np.mean([cap if row["transfer_labels_to_80pct"] is None
                                     else row["transfer_labels_to_80pct"] for row in run_rows]))
    ratio = transfer_capped / cold_capped if cold_capped > 0 else None
    censored = cold_mean is None or transfer_mean is None
    return {
        "config": {"source_size": source_size, "target_similarity": target_similarity,
                   "n_factors": n_factors, "n_categories": n_categories},
        "rule_shifts": shifts, "seeds": seeds, "per_seed": run_rows,
        "cold_labels_to_80pct": cold_mean,
        "transfer_labels_to_80pct": transfer_mean,
        "cold_labels_capped_mean": cold_capped,
        "transfer_labels_capped_mean": transfer_capped,
        "reduction_pct": (1 - ratio) * 100 if ratio is not None else None,
        "censored": censored,
        "censor_cap_labels": cap,
        "cold_reached_seeds": sum(row["cold_labels_to_80pct"] is not None for row in run_rows),
        "transfer_reached_seeds": sum(row["transfer_labels_to_80pct"] is not None for row in run_rows),
        "cold_final_accuracy": float(np.mean([row["cold_final_accuracy"] for row in run_rows])),
        "transfer_final_accuracy": float(np.mean([row["transfer_final_accuracy"] for row in run_rows])),
    }


def run_dlj_01_sweep(seeds: list[int] | None = None) -> list[dict]:
    seeds = SEEDS if seeds is None else seeds
    defaults = SweepConfig()
    values: dict[str, list[int | float]] = {
        "n_factors": [4, 6, 8, 10],
        "noise_level": [0.0, 0.05, 0.10, 0.20],
        "n_categories": [2, 4, 6, 8],
        "items_per_round": [25, 50, 100],
        "pool_size": [500, 1000, 2000, 5000],
    }
    cache: dict[SweepConfig, dict] = {}

    def cell(config: SweepConfig) -> dict:
        if config not in cache:
            cache[config] = run_dlj_01_cell(config, seeds=seeds)
        return cache[config]

    axes = {
        name: {str(value): cell(replace(defaults, **{name: value})) for value in axis_values}
        for name, axis_values in values.items()
    }
    heatmap = {str(noise): {str(dims): cell(replace(defaults, noise_level=noise, n_factors=dims))
                            for dims in values["n_factors"]} for noise in values["noise_level"]}
    output = {
        "experiment": "EXP-DLJ-01 parameter sweep", "dataset": "deterministic_synthetic_regions",
        "defaults": asdict(defaults), "seeds": seeds, "axes": axes,
        "heatmap_noise_x_factors": heatmap,
        "cells": list(cache.values()),
        "caveat": "Training labels alone are flipped by noise; held-out truth stays clean. Synthetic regional rules do not establish AG News performance.",
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "exp_dlj_01_sweep_results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    return list(cache.values())


def run_dlj_02_sweep(seeds: list[int] | None = None) -> list[dict]:
    seeds = SEEDS if seeds is None else seeds
    defaults: dict[str, int | float] = {"source_size": 3000, "target_similarity": 1.0, "n_factors": 6}
    values: dict[str, list[int | float]] = {
        "source_size": [500, 1000, 2000, 3000],
        "target_similarity": [1.0, 0.75, 0.5, 0.25],
        "n_factors": [4, 6, 8, 10],
    }
    cache: dict[tuple[int, float, int], dict] = {}

    def cell(config: dict[str, int | float]) -> dict:
        key = (int(config["source_size"]), float(config["target_similarity"]), int(config["n_factors"]))
        if key not in cache:
            cache[key] = run_dlj_02_cell(source_size=key[0], target_similarity=key[1], n_factors=key[2], seeds=seeds)
        return cache[key]

    axes = {name: {str(value): cell({**defaults, name: value}) for value in axis_values}
            for name, axis_values in values.items()}
    heatmap = {str(source): {str(similarity): cell({**defaults, "source_size": source,
                                                   "target_similarity": similarity})
                             for similarity in values["target_similarity"]} for source in values["source_size"]}
    output = {
        "experiment": "EXP-DLJ-02 parameter sweep", "dataset": "deterministic_synthetic_regions",
        "defaults": defaults, "seeds": seeds, "axes": axes,
        "heatmap_source_x_similarity": heatmap,
        "cells": list(cache.values()),
        "caveat": "Similarity remaps category action rules, not input-feature distributions. Unreached runs are capped at 525 labels for plotted reduction; flagged censored cells are estimates, not exact thresholds.",
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "exp_dlj_02_sweep_results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    return list(cache.values())


if __name__ == "__main__":
    print(f"DLJ-01 sweep: {len(run_dlj_01_sweep())} cells completed")
    print(f"DLJ-02 sweep: {len(run_dlj_02_sweep())} cells completed")
