"""EXP-DLJ-02: copy learned JM centroids into a cold project."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import numpy as np

from experiments.active_learning_harness import LabeledItem, heldout_accuracy, make_engine, teach
from experiments.exp_dlj_01_active_learning import ACTIONS, _generate_synthetic_agnews, _local_agnews, extract_factors
from jm_core import JudgmentMemoryEngine


RESULT_PATH = Path(__file__).parent / "results" / "exp_dlj_02_results.json"


def _items(rows: list[tuple[str, str]]) -> list[LabeledItem]:
    return [LabeledItem(text, extract_factors(text), action) for text, action in rows]


def load_transfer_data(seed: int = 20261125) -> tuple[list[LabeledItem], list[LabeledItem], list[LabeledItem], str]:
    source_rows = _local_agnews("train", 3000)
    target_rows = _local_agnews("test", 2500) if source_rows is not None else None
    origin = "ag_news_cached" if source_rows is not None and target_rows is not None else "synthetic_agnews_shape"
    if origin != "ag_news_cached":
        source_rows = _generate_synthetic_agnews(3000, seed)
        target_rows = _generate_synthetic_agnews(2500, seed + 1)
    assert source_rows is not None and target_rows is not None
    return _items(source_rows), _items(target_rows[:2000]), _items(target_rows[2000:]), origin


def train_source(source_items: list[LabeledItem]) -> JudgmentMemoryEngine:
    if not source_items:
        raise ValueError("source items cannot be empty")
    observed_actions = {item.action for item in source_items}
    actions = ACTIONS if observed_actions == set(ACTIONS) else sorted(observed_actions)
    engine = make_engine(actions, "source", factors=list(source_items[0].factors),
                         categories=sorted({item.category for item in source_items}))
    teach(engine, source_items)
    return engine


def measure_variant(
    pool: list[LabeledItem], test_items: list[LabeledItem], *, seed: int,
    transferred_centroids: dict[str, list[float]] | None = None,
    max_labels: int = 500, interval: int = 25, target: float = 0.80,
) -> dict:
    """Evaluate before labels and after each labeled block; zero is meaningful."""
    if max_labels > len(pool) or interval < 1:
        raise ValueError("invalid measurement budget")
    observed_actions = {item.action for item in pool + test_items}
    actions = ACTIONS if observed_actions == set(ACTIONS) else sorted(observed_actions)
    engine = make_engine(actions, "target", factors=list(pool[0].factors),
                         categories=sorted({item.category for item in pool + test_items}))
    if transferred_centroids is not None:
        if set(transferred_centroids) != set(engine.centroids):
            raise ValueError("source and target centroid keys differ")
        engine.centroids = deepcopy(transferred_centroids)
    order = np.random.default_rng(seed).permutation(len(pool))[:max_labels]
    trajectory = [{"n_labels": 0, "accuracy": heldout_accuracy(engine, test_items)}]
    for end in range(interval, max_labels + 1, interval):
        start = end - interval
        teach(engine, [pool[int(i)] for i in order[start:end]])
        trajectory.append({"n_labels": end, "accuracy": heldout_accuracy(engine, test_items)})
    reached = next((point["n_labels"] for point in trajectory if point["accuracy"] >= target), None)
    return {"seed": seed, "trajectory": trajectory, "labels_to_target": reached, "final_accuracy": trajectory[-1]["accuracy"]}


def run_exp_dlj_02(seeds: list[int] | None = None) -> dict:
    seeds = seeds or [42, 123, 456, 789, 1024]
    source, pool, test_items, origin = load_transfer_data()
    source_engine = train_source(source)
    exported = source_engine.export_state()
    centroids = exported["centroids"]
    runs = {
        "cold_start": [measure_variant(pool, test_items, seed=seed) for seed in seeds],
        "transfer": [measure_variant(pool, test_items, seed=seed, transferred_centroids=centroids) for seed in seeds],
    }
    cold_labels = [row["labels_to_target"] for row in runs["cold_start"]]
    transfer_labels = [row["labels_to_target"] for row in runs["transfer"]]
    all_reached = all(value is not None for value in cold_labels + transfer_labels)
    cold_mean = float(np.mean(cold_labels)) if all_reached else None
    transfer_mean = float(np.mean(transfer_labels)) if all_reached else None
    ratio = transfer_mean / cold_mean if cold_mean is not None and cold_mean > 0 and transfer_mean is not None else None
    result = {
        "experiment": "EXP-DLJ-02",
        "dataset": origin,
        "source_labels": len(source),
        "target_pool_size": len(pool),
        "target_test_size": len(test_items),
        "measurement_interval": 25,
        "max_target_labels": 500,
        "target_accuracy": 0.80,
        "seeds": seeds,
        "source_training_accuracy": heldout_accuracy(source_engine, test_items),
        "runs": runs,
        "cold_mean_labels_to_target": cold_mean,
        "transfer_mean_labels_to_target": transfer_mean,
        "transfer_to_cold_ratio": ratio,
        "reduction_percent": (1 - ratio) * 100 if ratio is not None else None,
        "PASS": ratio is not None and ratio <= 0.40,
    }
    if not all_reached:
        result["boundary"] = "At least one run did not reach 80% within 500 target labels; reduction is not estimable."
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    outcome = run_exp_dlj_02()
    print(f"EXP-DLJ-02 PASS: {outcome['PASS']} ({outcome['dataset']})")
