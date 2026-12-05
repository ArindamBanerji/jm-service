"""EXP-DLJ-01: centroid coverage selection versus k-NN uncertainty."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from experiments.active_learning_harness import LabeledItem, Strategy, run_active_learning_experiment


ACTIONS = ["world", "sports", "business", "scitech"]
FACTOR_NAMES = ["text_length", "word_count", "avg_word_length", "uppercase_ratio", "digit_ratio", "punctuation_density"]
RESULT_PATH = Path(__file__).parent / "results" / "exp_dlj_01_results.json"


def extract_factors(text: str) -> dict[str, float]:
    """Six inexpensive document-shape features, clipped into [0, 1]."""
    words = text.split()
    letters = [character for character in text if character.isalpha()]
    punctuation = [character for character in text if not character.isalnum() and not character.isspace()]
    average_word_length = sum(sum(character.isalpha() for character in word) for word in words) / max(len(words), 1)
    return {
        "text_length": min(len(text) / 800, 1.0),
        "word_count": min(len(words) / 120, 1.0),
        "avg_word_length": min(average_word_length / 12, 1.0),
        "uppercase_ratio": sum(character.isupper() for character in letters) / max(len(letters), 1),
        "digit_ratio": sum(character.isdigit() for character in text) / max(len(text), 1),
        "punctuation_density": len(punctuation) / max(len(text), 1),
    }


_WORDS = {
    "world": ["international", "government", "diplomatic", "negotiation", "parliament", "delegation", "minister", "regional"],
    "sports": ["team", "win", "goal", "run", "play", "ball", "coach", "game"],
    "business": ["market", "company", "revenue", "finance", "shares", "investor", "quarter", "trading"],
    "scitech": ["microprocessor", "biotechnology", "algorithmic", "computational", "nanotechnology", "engineering", "laboratory", "cybersecurity"],
}


def _generate_synthetic_agnews(n: int, seed: int) -> list[tuple[str, str]]:
    """Balanced news-like text with learnable document-shape clusters."""
    rng = np.random.default_rng(seed)
    rows: list[tuple[str, str]] = []
    for i in range(n):
        action = ACTIONS[i % len(ACTIONS)]
        word_count = {"world": 75, "sports": 26, "business": 48, "scitech": 34}[action]
        count = max(8, word_count + int(rng.normal(0, 5)))
        words = rng.choice(_WORDS[action], size=count, replace=True).tolist()
        if action == "business":
            for j in range(3, len(words), 5):
                words[j] = f"{int(rng.integers(100, 9999))}"
        elif action == "scitech":
            for j in range(4, len(words), 8):
                words[j] = f"{words[j].upper()}{int(rng.integers(10, 99))}"
        elif action == "world":
            for j in range(6, len(words), 9):
                words[j] += ","
        else:
            for j in range(5, len(words), 8):
                words[j] += "!"
        rows.append((" ".join(words).capitalize() + ".", action))
    rng.shuffle(rows)
    return rows


def _local_agnews(split: str, count: int) -> list[tuple[str, str]] | None:
    """Use a cached HF AG News split; never require a network download."""
    try:
        from datasets import DownloadConfig, config as datasets_config, load_dataset  # type: ignore[import]

        cache_root = Path(datasets_config.HF_DATASETS_CACHE)
        if not any(cache_root.glob("*ag_news*")):
            return None

        dataset = load_dataset("ag_news", split=f"{split}[:{count}]", download_config=DownloadConfig(local_files_only=True))
        return [(str(row["text"]), ACTIONS[int(row["label"])]) for row in dataset]
    except (ImportError, OSError, ValueError, RuntimeError):
        return None


def load_data(pool_size: int = 5000, test_size: int = 1000, seed: int = 42) -> tuple[list[LabeledItem], list[LabeledItem], str]:
    if pool_size < 1 or test_size < 1:
        raise ValueError("pool and test sizes must be positive")
    train = _local_agnews("train", pool_size)
    test = _local_agnews("test", test_size) if train is not None else None
    source = "ag_news_cached" if train is not None and test is not None else "synthetic_agnews_shape"
    if source != "ag_news_cached":
        generated = _generate_synthetic_agnews(pool_size + test_size, seed)
        train, test = generated[:pool_size], generated[pool_size:]
    assert train is not None and test is not None
    return (
        [LabeledItem(text, extract_factors(text), action) for text, action in train],
        [LabeledItem(text, extract_factors(text), action) for text, action in test],
        source,
    )


def load_ag_news_as_dlj_items(
    pool_size: int = 5000, test_size: int = 1000, seed: int = 42,
) -> tuple[list[LabeledItem], list[LabeledItem], str]:
    """Compatibility name for the cached AG News or deterministic fallback loader."""
    return load_data(pool_size, test_size, seed)


def run_exp_dlj_01(seeds: list[int] | None = None, max_items: int = 5000) -> dict:
    seeds = seeds or [42, 123, 456, 789, 1024]
    if max_items < 50:
        raise ValueError("at least 50 pool items are required")
    pool, test, source = load_data(max_items, 1000, seed=20261125)
    strategies: tuple[Strategy, ...] = ("random", "uncertainty", "centroid_distance")
    runs = {
        strategy: [run_active_learning_experiment(pool, test, strategy, seed=seed).to_dict() for seed in seeds]
        for strategy in strategies
    }
    centroid_final = float(np.mean([row["final_accuracy"] for row in runs["centroid_distance"]]))
    uncertainty_final = float(np.mean([row["final_accuracy"] for row in runs["uncertainty"]]))
    reach_by_300 = all(row["labels_to_target"] is not None and row["labels_to_target"] <= 300 for row in runs["centroid_distance"])
    result = {
        "experiment": "EXP-DLJ-01",
        "dataset": source,
        "pool_size": len(pool),
        "test_size": len(test),
        "seed_size": 50,
        "rounds": 10,
        "batch_size": 50,
        "target_accuracy": 0.85,
        "seeds": seeds,
        "runs": runs,
        "mean_final_accuracy": {strategy: float(np.mean([row["final_accuracy"] for row in group])) for strategy, group in runs.items()},
        "centroid_reached_target_by_300_all_seeds": reach_by_300,
        "centroid_within_one_point_of_uncertainty": centroid_final >= uncertainty_final - 0.01,
        "PASS": reach_by_300 or centroid_final >= uncertainty_final - 0.01,
    }
    if not result["PASS"]:
        result["boundary"] = "Centroid distance samples coverage gaps; k-NN uncertainty samples decision boundaries. Keep both strategies."
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    outcome = run_exp_dlj_01()
    print(f"EXP-DLJ-01 PASS: {outcome['PASS']} ({outcome['dataset']})")
