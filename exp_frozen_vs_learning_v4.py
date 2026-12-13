"""
EXP-N2: Frozen vs Learning — isolate the incremental value of RGI's learning mechanism.

Two identical ProfileScorers, same initial centroids, same case stream, same factors.
One freezes after initialization. The other learns from each verified outcome.

Datasets: synthetic (200 cases) and NHAMCS (1000 cases).
Seeds: 5 per dataset.
Metrics: cumulative accuracy, rolling accuracy (window=20), per-action recall,
         costly errors (missed escalations), corrections vs degradations,
         fixed evaluation panel at checkpoints.
"""

import json
import os
import sys
import numpy as np
from copy import deepcopy
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Any

# ---------------------------------------------------------------------------
# GAE imports
# ---------------------------------------------------------------------------
try:
    from gae import build_profile_scorer
except ImportError:
    print("ERROR: pip install graph-attention-engine")
    sys.exit(1)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    spread = z * np.sqrt((p * (1 - p) + z**2 / (4 * n)) / n) / denom
    return (max(0.0, centre - spread), min(1.0, centre + spread))


def factors_to_array(case: dict, factor_key: str, factor_names: list[str] | None = None) -> np.ndarray:
    """Convert factors from either list or dict format to numpy array."""
    raw = case[factor_key]
    if isinstance(raw, list):
        return np.array(raw, dtype=np.float64)
    elif isinstance(raw, dict):
        if factor_names is None:
            factor_names = sorted(raw.keys())
        return np.array([raw.get(f, 0.5) for f in factor_names], dtype=np.float64)
    else:
        raise TypeError(f"Unexpected factors type: {type(raw)}")


def stratified_split(data: list[dict], seed: int, test_frac: float = 0.3):
    """Stratified train/test split with largest-remainder allocation."""
    rng = np.random.RandomState(seed)
    by_cat: dict[str, list] = {}
    for item in data:
        by_cat.setdefault(item["category"], []).append(item)

    test_ids: set[str] = set()
    for cat, items in by_cat.items():
        shuffled = list(items)
        rng.shuffle(shuffled)
        n_test = round(len(items) * test_frac)
        for item in shuffled[:n_test]:
            test_ids.add(item["id"])

    train = [s for s in data if s["id"] not in test_ids]
    test = [s for s in data if s["id"] in test_ids]
    # Shuffle train order
    train_copy = list(train)
    rng.shuffle(train_copy)
    return train_copy, test


def build_initial_scorer(categories, actions, n_factors, train_data, use_uniform=True):
    """Build a scorer — uniform centroids (default) or data-driven."""
    if use_uniform:
        # Uniform centroids — both scorers start from the same random baseline
        # This isolates the learning effect: frozen stays here, learning improves
        centroids = {cat: {act: [0.5] * n_factors for act in actions} for cat in categories}
    else:
        # Data-driven centroids from training data
        sums: dict[str, dict[str, np.ndarray]] = {}
        counts: dict[str, dict[str, int]] = {}
        for cat in categories:
            sums[cat] = {act: np.zeros(n_factors) for act in actions}
            counts[cat] = {act: 0 for act in actions}
        for case in train_data:
            cat = case["category"]
            act = case.get("oracle_action", case.get("physician_action", ""))
            fkey = "gt_factors" if "gt_factors" in case else "factors"
            factors = np.array(case[fkey], dtype=np.float64)
            sums[cat][act] += factors
            counts[cat][act] += 1
        centroids = {}
        for cat in categories:
            centroids[cat] = {}
            for act in actions:
                if counts[cat][act] > 0:
                    centroids[cat][act] = (sums[cat][act] / counts[cat][act]).tolist()
                else:
                    centroids[cat][act] = [0.5] * n_factors

    return build_profile_scorer(categories, actions, centroids, n_factors=n_factors)


@dataclass
class RunResult:
    seed: int = 0
    dataset: str = ""
    # Cumulative
    frozen_correct: int = 0
    learning_correct: int = 0
    total: int = 0
    # Per-action recall
    frozen_recall: dict = field(default_factory=dict)
    learning_recall: dict = field(default_factory=dict)
    # Costly errors (missed escalations)
    frozen_missed_escalations: int = 0
    learning_missed_escalations: int = 0
    total_escalations: int = 0
    # Corrections vs degradations
    corrections: int = 0  # frozen wrong, learning right
    degradations: int = 0  # frozen right, learning wrong
    both_right: int = 0
    both_wrong: int = 0
    # Checkpoint panel accuracies
    checkpoints: list = field(default_factory=list)
    # Rolling accuracy (last entry)
    frozen_rolling_final: float = 0.0
    learning_rolling_final: float = 0.0


def run_experiment(data: list[dict], categories: list[str], actions: list[str],
                   n_factors: int, factor_key: str, action_key: str,
                   seed: int, dataset_name: str, factor_names: list[str] | None = None,
                   checkpoint_panel_size: int = 60,
                   rolling_window: int = 20) -> RunResult:
    """Run frozen vs learning on one seed."""

    train, test = stratified_split(data, seed)

    # Build two identical scorers from training data centroids
    frozen_scorer = build_initial_scorer(categories, actions, n_factors, train)
    learning_scorer = build_initial_scorer(categories, actions, n_factors, train)

    # Freeze the frozen scorer
    frozen_scorer.freeze()

    # Fixed evaluation panel = test set
    panel = test[:checkpoint_panel_size]

    # Track per-case results on the sequential stream (train set, in order)
    frozen_stream_correct = []
    learning_stream_correct = []

    # Per-action tracking
    action_tp = {act: {"frozen": 0, "learning": 0, "total": 0} for act in actions}

    # Costly errors
    escalate_action = "escalate"
    frozen_missed_esc = 0
    learning_missed_esc = 0
    total_esc = 0

    # Corrections / degradations
    corrections = 0
    degradations = 0
    both_right = 0
    both_wrong = 0

    # Checkpoints: evaluate panel at intervals
    checkpoint_intervals = [20, 40, 60, 80, 100, 120, 140]
    # Filter to what's available
    checkpoint_intervals = [c for c in checkpoint_intervals if c <= len(train)]
    checkpoints = []

    for i, case in enumerate(train):
        factors = factors_to_array(case, factor_key, factor_names)
        cat = case["category"]
        cat_idx = categories.index(cat)
        true_action = case[action_key]
        true_idx = actions.index(true_action)

        # Score with both
        frozen_result = frozen_scorer.score(factors, category_index=cat_idx)
        learning_result = learning_scorer.score(factors, category_index=cat_idx)

        f_correct = frozen_result.action_index == true_idx
        l_correct = learning_result.action_index == true_idx

        frozen_stream_correct.append(f_correct)
        learning_stream_correct.append(l_correct)

        # Per-action
        if true_action in action_tp:
            action_tp[true_action]["total"] += 1
            if f_correct:
                action_tp[true_action]["frozen"] += 1
            if l_correct:
                action_tp[true_action]["learning"] += 1

        # Escalation misses
        if true_action == escalate_action:
            total_esc += 1
            if not f_correct:
                frozen_missed_esc += 1
            if not l_correct:
                learning_missed_esc += 1

        # Corrections / degradations
        if not f_correct and l_correct:
            corrections += 1
        elif f_correct and not l_correct:
            degradations += 1
        elif f_correct and l_correct:
            both_right += 1
        else:
            both_wrong += 1

        # Learning scorer updates (frozen scorer does not)
        learning_scorer.update(
            f=factors,
            category_index=cat_idx,
            action_index=learning_result.action_index,
            correct=(learning_result.action_index == true_idx),
        )

        # Checkpoint: evaluate the fixed panel
        if (i + 1) in checkpoint_intervals:
            f_panel = 0
            l_panel = 0
            for pcase in panel:
                pf = factors_to_array(pcase, factor_key, factor_names)
                pcat_idx = categories.index(pcase["category"])
                ptrue_idx = actions.index(pcase[action_key])
                fr = frozen_scorer.score(pf, category_index=pcat_idx)
                lr = learning_scorer.score(pf, category_index=pcat_idx)
                if fr.action_index == ptrue_idx:
                    f_panel += 1
                if lr.action_index == ptrue_idx:
                    l_panel += 1
            checkpoints.append({
                "decisions": i + 1,
                "frozen_panel_acc": round(f_panel / len(panel), 4),
                "learning_panel_acc": round(l_panel / len(panel), 4),
                "delta_pp": round((l_panel - f_panel) / len(panel) * 100, 1),
            })

    # Compute final metrics
    frozen_total = sum(frozen_stream_correct)
    learning_total = sum(learning_stream_correct)
    n = len(train)

    # Rolling accuracy (last window)
    w = min(rolling_window, n)
    frozen_rolling = sum(frozen_stream_correct[-w:]) / w
    learning_rolling = sum(learning_stream_correct[-w:]) / w

    # Per-action recall
    frozen_recall = {}
    learning_recall = {}
    for act in actions:
        t = action_tp[act]["total"]
        if t > 0:
            frozen_recall[act] = round(action_tp[act]["frozen"] / t, 4)
            learning_recall[act] = round(action_tp[act]["learning"] / t, 4)
        else:
            frozen_recall[act] = None
            learning_recall[act] = None

    return RunResult(
        seed=seed,
        dataset=dataset_name,
        frozen_correct=frozen_total,
        learning_correct=learning_total,
        total=n,
        frozen_recall=frozen_recall,
        learning_recall=learning_recall,
        frozen_missed_escalations=frozen_missed_esc,
        learning_missed_escalations=learning_missed_esc,
        total_escalations=total_esc,
        corrections=corrections,
        degradations=degradations,
        both_right=both_right,
        both_wrong=both_wrong,
        checkpoints=checkpoints,
        frozen_rolling_final=round(frozen_rolling, 4),
        learning_rolling_final=round(learning_rolling, 4),
    )


def find_case_example(data, categories, actions, n_factors, factor_key, action_key, seed, factor_names=None):
    """Find a genuine case where learning changed the recommendation."""
    train, test = stratified_split(data, seed)
    frozen_scorer = build_initial_scorer(categories, actions, n_factors, train)
    learning_scorer = build_initial_scorer(categories, actions, n_factors, train)
    frozen_scorer.freeze()

    examples = []
    for i, case in enumerate(train):
        factors = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        true_idx = actions.index(case[action_key])

        fr = frozen_scorer.score(factors, category_index=cat_idx)
        lr = learning_scorer.score(factors, category_index=cat_idx)

        # Learning scorer got it right, frozen got it wrong
        if lr.action_index == true_idx and fr.action_index != true_idx:
            examples.append({
                "decision_number": i + 1,
                "case_id": case.get("id", f"case-{i}"),
                "category": case["category"],
                "true_action": case[action_key],
                "frozen_action": actions[fr.action_index],
                "learning_action": actions[lr.action_index],
                "frozen_confidence": round(fr.confidence, 3),
                "learning_confidence": round(lr.confidence, 3),
                "text_preview": case.get("text", "")[:200] if "text" in case else None,
            })

        learning_scorer.update(
            f=factors,
            category_index=cat_idx,
            action_index=lr.action_index,
            correct=(lr.action_index == true_idx),
        )

    return examples


def main():
    seeds = [0, 1, 2, 3, 4]

    # ── Synthetic dataset ──
    synth_path = Path("synthetic_clinical_200.json")
    if not synth_path.exists():
        synth_path = Path("jm-service/synthetic_clinical_200.json")
    if not synth_path.exists():
        print(f"ERROR: Cannot find synthetic_clinical_200.json")
        sys.exit(1)

    synth_data = json.loads(synth_path.read_text())
    synth_categories = sorted(set(s["category"] for s in synth_data))
    synth_actions = ["discharge", "monitor", "escalate", "refer_specialist"]
    synth_n_factors = len(synth_data[0]["gt_factors"])

    print("=" * 70)
    print("EXP-N2: Frozen vs Learning — Isolating the Value of Learning")
    print("=" * 70)

    # ── Synthetic runs ──
    print(f"\n--- Synthetic dataset ({len(synth_data)} cases, {len(seeds)} seeds) ---")
    synth_results = []
    for seed in seeds:
        r = run_experiment(
            synth_data, synth_categories, synth_actions, synth_n_factors,
            factor_key="gt_factors", action_key="physician_action",
            seed=seed, dataset_name="synthetic",
        )
        synth_results.append(r)
        f_acc = r.frozen_correct / r.total * 100
        l_acc = r.learning_correct / r.total * 100
        delta = l_acc - f_acc
        print(f"  Seed {seed}: frozen={f_acc:.1f}% learning={l_acc:.1f}% "
              f"delta=+{delta:.1f}pp corrections={r.corrections} degradations={r.degradations}")

    # Aggregate synthetic
    f_mean = np.mean([r.frozen_correct / r.total for r in synth_results]) * 100
    l_mean = np.mean([r.learning_correct / r.total for r in synth_results]) * 100
    f_std = np.std([r.frozen_correct / r.total for r in synth_results]) * 100
    l_std = np.std([r.learning_correct / r.total for r in synth_results]) * 100
    corr_mean = np.mean([r.corrections for r in synth_results])
    degr_mean = np.mean([r.degradations for r in synth_results])
    print(f"\n  SYNTHETIC SUMMARY:")
    print(f"    Frozen:   {f_mean:.1f}% ± {f_std:.1f}%")
    print(f"    Learning: {l_mean:.1f}% ± {l_std:.1f}%")
    print(f"    Delta:    +{l_mean - f_mean:.1f} pp")
    print(f"    Avg corrections: {corr_mean:.1f}, avg degradations: {degr_mean:.1f}")
    print(f"    Correction ratio: {corr_mean:.1f} : {degr_mean:.1f}")

    # Checkpoint summary (seed 0)
    if synth_results[0].checkpoints:
        print(f"\n  Checkpoint panel (seed 0, {min(60, len(synth_data))} held-out cases):")
        for cp in synth_results[0].checkpoints:
            print(f"    After {cp['decisions']:3d} decisions: "
                  f"frozen={cp['frozen_panel_acc']*100:.1f}% "
                  f"learning={cp['learning_panel_acc']*100:.1f}% "
                  f"delta=+{cp['delta_pp']:.1f}pp")

    # Case example
    examples = find_case_example(
        synth_data, synth_categories, synth_actions, synth_n_factors,
        "gt_factors", "physician_action", seed=0,
    )
    if examples:
        ex = examples[len(examples) // 2]  # Pick a mid-stream example
        print(f"\n  Case example (decision #{ex['decision_number']}):")
        print(f"    Category: {ex['category']}, True: {ex['true_action']}")
        print(f"    Frozen predicted: {ex['frozen_action']} (conf={ex['frozen_confidence']})")
        print(f"    Learning predicted: {ex['learning_action']} (conf={ex['learning_confidence']})")
        if ex.get("text_preview"):
            print(f"    Text: {ex['text_preview']}...")

    # ── NHAMCS dataset ──
    nhamcs_path = Path("nhamcs_clinical_1000.json")
    if not nhamcs_path.exists():
        nhamcs_path = Path("jm-service/nhamcs_clinical_1000.json")
    if not nhamcs_path.exists():
        print(f"\n--- NHAMCS dataset not found, skipping ---")
        nhamcs_results = []
    else:
        nhamcs_data = json.loads(nhamcs_path.read_text())
        nhamcs_categories = sorted(set(s["category"] for s in nhamcs_data))
        nhamcs_actions = sorted(set(s["physician_action"] for s in nhamcs_data))
        nhamcs_factor_key = "gt_factors" if "gt_factors" in nhamcs_data[0] else "factors"
        raw_f = nhamcs_data[0][nhamcs_factor_key]
        if isinstance(raw_f, dict):
            nhamcs_factor_names = sorted(raw_f.keys())
            nhamcs_n_factors = len(nhamcs_factor_names)
        else:
            nhamcs_factor_names = None
            nhamcs_n_factors = len(raw_f)

        print(f"\n--- NHAMCS dataset ({len(nhamcs_data)} cases, {len(seeds)} seeds) ---")
        print(f"    Actions: {nhamcs_actions}")
        nhamcs_results = []
        for seed in seeds:
            r = run_experiment(
                nhamcs_data, nhamcs_categories, nhamcs_actions, nhamcs_n_factors,
                factor_key=nhamcs_factor_key, action_key="physician_action",
                seed=seed, dataset_name="nhamcs", factor_names=nhamcs_factor_names,
            )
            nhamcs_results.append(r)
            f_acc = r.frozen_correct / r.total * 100
            l_acc = r.learning_correct / r.total * 100
            delta = l_acc - f_acc
            print(f"  Seed {seed}: frozen={f_acc:.1f}% learning={l_acc:.1f}% "
                  f"delta=+{delta:.1f}pp corrections={r.corrections} degradations={r.degradations}")

        # Aggregate NHAMCS
        f_mean_n = np.mean([r.frozen_correct / r.total for r in nhamcs_results]) * 100
        l_mean_n = np.mean([r.learning_correct / r.total for r in nhamcs_results]) * 100
        f_std_n = np.std([r.frozen_correct / r.total for r in nhamcs_results]) * 100
        l_std_n = np.std([r.learning_correct / r.total for r in nhamcs_results]) * 100
        corr_n = np.mean([r.corrections for r in nhamcs_results])
        degr_n = np.mean([r.degradations for r in nhamcs_results])
        print(f"\n  NHAMCS SUMMARY:")
        print(f"    Frozen:   {f_mean_n:.1f}% ± {f_std_n:.1f}%")
        print(f"    Learning: {l_mean_n:.1f}% ± {l_std_n:.1f}%")
        print(f"    Delta:    +{l_mean_n - f_mean_n:.1f} pp")
        print(f"    Avg corrections: {corr_n:.1f}, avg degradations: {degr_n:.1f}")

        # Escalation safety
        f_esc = np.mean([r.frozen_missed_escalations for r in nhamcs_results])
        l_esc = np.mean([r.learning_missed_escalations for r in nhamcs_results])
        t_esc = np.mean([r.total_escalations for r in nhamcs_results])
        print(f"    Missed escalations: frozen={f_esc:.1f}/{t_esc:.0f} "
              f"learning={l_esc:.1f}/{t_esc:.0f}")

    # ── Save results ──
    output = {
        "experiment": "EXP-N2: Frozen vs Learning",
        "objective": "Isolate incremental value of RGI learning mechanism",
        "method": "Two identical scorers, same centroids, same stream. One frozen, one learns.",
        "seeds": seeds,
        "synthetic": {
            "cases": len(synth_data),
            "results": [asdict(r) for r in synth_results],
            "summary": {
                "frozen_mean": round(f_mean, 1),
                "frozen_std": round(f_std, 1),
                "learning_mean": round(l_mean, 1),
                "learning_std": round(l_std, 1),
                "delta_pp": round(l_mean - f_mean, 1),
                "avg_corrections": round(float(corr_mean), 1),
                "avg_degradations": round(float(degr_mean), 1),
            },
        },
    }
    if nhamcs_results:
        output["nhamcs"] = {
            "cases": len(nhamcs_data),
            "results": [asdict(r) for r in nhamcs_results],
            "summary": {
                "frozen_mean": round(f_mean_n, 1),
                "frozen_std": round(f_std_n, 1),
                "learning_mean": round(l_mean_n, 1),
                "learning_std": round(l_std_n, 1),
                "delta_pp": round(l_mean_n - f_mean_n, 1),
                "avg_corrections": round(float(corr_n), 1),
                "avg_degradations": round(float(degr_n), 1),
            },
        }

    out_path = Path("exp_frozen_vs_learning_results.json")
    out_path.write_text(json.dumps(output, indent=2))
    print(f"\nSaved to {out_path}")
    print("\nDone.")


if __name__ == "__main__":
    main()
