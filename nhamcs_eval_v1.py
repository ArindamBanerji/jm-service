#!/usr/bin/env python3
"""
NHAMCS Evaluation — Run GAE ProfileScorer on real CDC ED data.

Uses nhamcs_clinical_1000.json (from nhamcs_parser_v3.py).
3 actions: discharge, monitor, escalate.
4 categories: chest_pain, respiratory, neurological, abdominal.
6 factors extracted from structured NHAMCS vitals/triage fields.

No Jev calls needed — NHAMCS fields ARE the factors.
Oracle = real physician disposition.
"""

import json
import math
import random
import sys
import time
from pathlib import Path

import numpy as np

from gae import build_profile_scorer

# ── Config ──

CATEGORIES = ["chest_pain", "respiratory", "neurological", "abdominal"]
ACTIONS = ["discharge", "monitor", "escalate"]
FACTORS = ["vitals_stability", "lab_trend", "comorbidity_load",
           "prior_response", "time_since_onset", "escalation_signal"]
N_FACTORS = len(FACTORS)
N_SEEDS = 5


def wilson_ci(correct: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a proportion."""
    if total == 0:
        return 0.0, 0.0
    p = correct / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denom
    return max(0, center - spread), min(1, center + spread)


def load_data(path: str = "nhamcs_clinical_1000.json") -> list[dict]:
    """Load NHAMCS scenarios."""
    with open(path) as f:
        data = json.load(f)
    print(f"Loaded {len(data)} NHAMCS scenarios")
    # Verify all actions are in our set
    actions = set(s["physician_action"] for s in data)
    print(f"Actions: {actions}")
    categories = set(s["category"] for s in data)
    print(f"Categories: {categories}")
    return data


def stratified_split(data: list[dict], test_frac: float = 0.3,
                     seed: int = 0) -> tuple[list[dict], list[dict]]:
    """Stratified train/test split by category."""
    rng = random.Random(seed)
    by_cat: dict[str, list[dict]] = {c: [] for c in CATEGORIES}
    for s in data:
        by_cat[s["category"]].append(s)

    train, test = [], []
    for cat in CATEGORIES:
        items = by_cat[cat][:]
        rng.shuffle(items)
        n_test = round(len(items) * test_frac)
        test.extend(items[:n_test])
        train.extend(items[n_test:])
    return train, test


def compute_centroids(scenarios: list[dict]) -> dict:
    """Compute data-driven centroids from training data means."""
    # Group by (category, action)
    groups: dict[tuple[str, str], list[list[float]]] = {}
    for s in scenarios:
        key = (s["category"], s["physician_action"])
        fvec = [s["factors"][f] for f in FACTORS]
        groups.setdefault(key, []).append(fvec)

    # Build centroids dict: {cat: {act: [factor_means]}}
    centroids: dict[str, dict[str, list[float]]] = {}
    for cat in CATEGORIES:
        centroids[cat] = {}
        for act in ACTIONS:
            key = (cat, act)
            if key in groups and len(groups[key]) >= 2:
                vecs = np.array(groups[key])
                centroids[cat][act] = vecs.mean(axis=0).tolist()
            else:
                # Fallback: global mean for this action across all categories
                all_vecs = []
                for c2 in CATEGORIES:
                    if (c2, act) in groups:
                        all_vecs.extend(groups[(c2, act)])
                if all_vecs:
                    centroids[cat][act] = np.array(all_vecs).mean(axis=0).tolist()
                else:
                    centroids[cat][act] = [0.5] * N_FACTORS
    return centroids


def score_scenarios(scorer, scenarios: list[dict]) -> tuple[int, int, dict]:
    """Score scenarios and return correct count, total, confusion matrix."""
    correct = 0
    total = len(scenarios)
    confusion = {a: {b: 0 for b in ACTIONS} for a in ACTIONS}

    for s in scenarios:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        result = scorer.score(fvec, category_index=ci)
        pred = ACTIONS[result.action_index]
        true = s["physician_action"]
        confusion[true][pred] += 1
        if pred == true:
            correct += 1

    return correct, total, confusion


def print_confusion(confusion: dict, label: str = ""):
    """Pretty-print confusion matrix."""
    print(f"\n  Confusion Matrix{' — ' + label if label else ''} (rows=true, cols=predicted):")
    header = "".join(f"{a:>12}" for a in ACTIONS)
    print(f"{'':>20}{header}")
    for true_act in ACTIONS:
        row = ""
        for pred_act in ACTIONS:
            v = confusion[true_act][pred_act]
            marker = " ◀" if true_act == pred_act else "  "
            row += f"{v:>10}{marker}"
        print(f"{true_act:>20}{row}")


def experiment_a_train_test(data: list[dict]) -> dict:
    """EXP-A: Train/test with data-driven centroids, multi-seed."""
    print("\n" + "=" * 60)
    print("  EXP-A: Train/test accuracy (data-driven centroids)")
    print("=" * 60)

    accuracies = []
    for seed in range(N_SEEDS):
        train, test = stratified_split(data, test_frac=0.3, seed=seed)
        centroids = compute_centroids(train)
        scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=N_FACTORS)

        # Train: update on training data
        for s in train:
            fvec = np.array([s["factors"][f] for f in FACTORS])
            ci = CATEGORIES.index(s["category"])
            ai = ACTIONS.index(s["physician_action"])
            scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

        # Test
        correct, total, confusion = score_scenarios(scorer, test)
        acc = correct / total
        accuracies.append(acc)
        lo, hi = wilson_ci(correct, total)
        print(f"  Seed {seed}: {correct}/{total} = {acc:.1%} [{lo:.1%}, {hi:.1%}]")

    mean_acc = np.mean(accuracies)
    std_acc = np.std(accuracies)
    print(f"\n  Mean: {mean_acc:.1%} ± {std_acc:.1%} ({N_SEEDS} seeds)")

    # Run one more time with seed 0 for the confusion matrix
    train, test = stratified_split(data, test_frac=0.3, seed=0)
    centroids = compute_centroids(train)
    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=N_FACTORS)
    for s in train:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        ai = ACTIONS.index(s["physician_action"])
        scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)
    correct, total, confusion = score_scenarios(scorer, test)
    print_confusion(confusion, "seed 0")

    # Per-action metrics
    print(f"\n  Per-Action Metrics (seed 0):")
    for act in ACTIONS:
        tp = confusion[act][act]
        fn = sum(confusion[act][b] for b in ACTIONS) - tp
        fp = sum(confusion[a][act] for a in ACTIONS) - tp
        sens = tp / (tp + fn) if (tp + fn) > 0 else 0
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0
        support = tp + fn
        lo, hi = wilson_ci(tp, support)
        print(f"    {act:>12}: sens={sens:.1%} [{lo:.1%},{hi:.1%}]  prec={prec:.1%}  n={support}")

    return {
        "mean_accuracy": float(mean_acc),
        "std": float(std_acc),
        "seeds": N_SEEDS,
        "confusion_seed0": confusion,
        "centroids_seed0": centroids,
    }


def experiment_b_learning_curve(data: list[dict]) -> dict:
    """EXP-B: Learning curve — accuracy vs training set size."""
    print("\n" + "=" * 60)
    print("  EXP-B: Learning curve (accuracy vs training size)")
    print("=" * 60)

    train_full, test = stratified_split(data, test_frac=0.3, seed=0)
    checkpoints = [25, 50, 100, 150, 200, 300, 500, len(train_full)]
    results = []

    for cp in checkpoints:
        if cp > len(train_full):
            continue
        train_sub = train_full[:cp]
        centroids = compute_centroids(train_sub)
        scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=N_FACTORS)
        for s in train_sub:
            fvec = np.array([s["factors"][f] for f in FACTORS])
            ci = CATEGORIES.index(s["category"])
            ai = ACTIONS.index(s["physician_action"])
            scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)
        correct, total, _ = score_scenarios(scorer, test)
        acc = correct / total
        lo, hi = wilson_ci(correct, total)
        results.append({"n_train": cp, "accuracy": float(acc), "ci_lo": lo, "ci_hi": hi})
        print(f"  N={cp:>4}: {correct}/{total} = {acc:.1%} [{lo:.1%}, {hi:.1%}]")

    return {"checkpoints": results}


def experiment_c_difficulty(data: list[dict]) -> dict:
    """EXP-C: Accuracy by difficulty level."""
    print("\n" + "=" * 60)
    print("  EXP-C: Accuracy by difficulty")
    print("=" * 60)

    train, test = stratified_split(data, test_frac=0.3, seed=0)
    centroids = compute_centroids(train)
    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=N_FACTORS)
    for s in train:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        ai = ACTIONS.index(s["physician_action"])
        scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

    by_diff: dict[str, list[bool]] = {"easy": [], "medium": [], "hard": []}
    for s in test:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        result = scorer.score(fvec, category_index=ci)
        pred = ACTIONS[result.action_index]
        by_diff[s["difficulty"]].append(pred == s["physician_action"])

    results = {}
    for diff in ["easy", "medium", "hard"]:
        items = by_diff[diff]
        if not items:
            continue
        correct = sum(items)
        total = len(items)
        acc = correct / total
        lo, hi = wilson_ci(correct, total)
        results[diff] = {"correct": correct, "total": total, "accuracy": float(acc)}
        print(f"  {diff:>8}: {correct}/{total} = {acc:.1%} [{lo:.1%}, {hi:.1%}]")

    return results


def experiment_d_category(data: list[dict]) -> dict:
    """EXP-D: Accuracy by clinical category."""
    print("\n" + "=" * 60)
    print("  EXP-D: Accuracy by clinical category")
    print("=" * 60)

    train, test = stratified_split(data, test_frac=0.3, seed=0)
    centroids = compute_centroids(train)
    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=N_FACTORS)
    for s in train:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        ai = ACTIONS.index(s["physician_action"])
        scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

    by_cat: dict[str, list[bool]] = {c: [] for c in CATEGORIES}
    for s in test:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        result = scorer.score(fvec, category_index=ci)
        pred = ACTIONS[result.action_index]
        by_cat[s["category"]].append(pred == s["physician_action"])

    results = {}
    for cat in CATEGORIES:
        items = by_cat[cat]
        correct = sum(items)
        total = len(items)
        acc = correct / total
        lo, hi = wilson_ci(correct, total)
        results[cat] = {"correct": correct, "total": total, "accuracy": float(acc)}
        print(f"  {cat:>15}: {correct}/{total} = {acc:.1%} [{lo:.1%}, {hi:.1%}]")

    return results


def experiment_e_esi(data: list[dict]) -> dict:
    """EXP-E: Accuracy by ESI triage level."""
    print("\n" + "=" * 60)
    print("  EXP-E: Accuracy by ESI triage level")
    print("=" * 60)

    train, test = stratified_split(data, test_frac=0.3, seed=0)
    centroids = compute_centroids(train)
    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=N_FACTORS)
    for s in train:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        ai = ACTIONS.index(s["physician_action"])
        scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

    by_esi: dict[int, list[bool]] = {}
    for s in test:
        esi = s.get("esi_level")
        if esi is None or esi not in range(1, 6):
            continue
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        result = scorer.score(fvec, category_index=ci)
        pred = ACTIONS[result.action_index]
        by_esi.setdefault(esi, []).append(pred == s["physician_action"])

    esi_labels = {1: "Immediate", 2: "Emergent", 3: "Urgent", 4: "Semi-urgent", 5: "Nonurgent"}
    results = {}
    for esi in sorted(by_esi.keys()):
        items = by_esi[esi]
        correct = sum(items)
        total = len(items)
        acc = correct / total
        lo, hi = wilson_ci(correct, total)
        results[f"ESI_{esi}"] = {"correct": correct, "total": total, "accuracy": float(acc)}
        print(f"  ESI {esi} ({esi_labels.get(esi, '?'):>12}): {correct}/{total} = {acc:.1%} [{lo:.1%}, {hi:.1%}]")

    return results


def experiment_f_latency(data: list[dict]) -> dict:
    """EXP-F: GAE scoring latency on NHAMCS data."""
    print("\n" + "=" * 60)
    print("  EXP-F: GAE local scoring latency")
    print("=" * 60)

    train, _ = stratified_split(data, test_frac=0.3, seed=0)
    centroids = compute_centroids(train)
    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=N_FACTORS)

    # Warm up
    fvec = np.array([0.5] * N_FACTORS)
    for _ in range(10):
        scorer.score(fvec, category_index=0)

    # Measure
    latencies = []
    for s in data[:200]:
        fvec = np.array([s["factors"][f] for f in FACTORS])
        ci = CATEGORIES.index(s["category"])
        t0 = time.perf_counter()
        scorer.score(fvec, category_index=ci)
        latencies.append((time.perf_counter() - t0) * 1000)

    latencies.sort()
    p50 = latencies[len(latencies) // 2]
    p90 = latencies[int(len(latencies) * 0.9)]
    p99 = latencies[int(len(latencies) * 0.99)]
    mean_lat = sum(latencies) / len(latencies)

    print(f"  200 calls: p50={p50:.3f}ms  p90={p90:.3f}ms  p99={p99:.3f}ms  mean={mean_lat:.3f}ms")

    return {"p50_ms": p50, "p90_ms": p90, "p99_ms": p99, "mean_ms": mean_lat, "n_calls": 200}


if __name__ == "__main__":
    data_path = "nhamcs_clinical_1000.json"
    if len(sys.argv) > 1:
        data_path = sys.argv[1]

    if not Path(data_path).exists():
        print(f"ERROR: {data_path} not found. Run nhamcs_parser_v3.py first.")
        sys.exit(1)

    data = load_data(data_path)

    print(f"\n{'=' * 60}")
    print(f"  NHAMCS Evaluation Suite")
    print(f"  {len(data)} real ED visits, 3 actions, 4 categories")
    print(f"  Oracle: physician disposition (CDC public data)")
    print(f"{'=' * 60}")

    results = {}
    results["A"] = experiment_a_train_test(data)
    results["B"] = experiment_b_learning_curve(data)
    results["C"] = experiment_c_difficulty(data)
    results["D"] = experiment_d_category(data)
    results["E"] = experiment_e_esi(data)
    results["F"] = experiment_f_latency(data)

    # Summary
    print(f"\n{'=' * 60}")
    print(f"  SUMMARY")
    print(f"{'=' * 60}")
    print(f"  Dataset: NHAMCS 2021 ED ({len(data)} visits)")
    print(f"  Actions: {ACTIONS}")
    print(f"  RGI accuracy: {results['A']['mean_accuracy']:.1%} ± {results['A']['std']:.1%} ({N_SEEDS} seeds)")
    print(f"  Latency: {results['F']['p50_ms']:.3f}ms p50")
    print(f"  Source: CDC NHAMCS 2021 Emergency Department Public-Use File")

    # Save
    out_path = "nhamcs_eval_results.json"
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"\n  Results saved to: {out_path}")
