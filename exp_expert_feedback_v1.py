"""
EXP-FEEDBACK: How much expert feedback is enough?
4 arms × 2 datasets × 10 seeds. Measures incremental learning,
targeted vs random selection, and cost-quality curve.

Arms:
  A: Frozen (no updates after warm-up)
  B: Full feedback (20/20 per block)
  C: Random review (k/20 per block, k=2,5,10)
  D: Targeted review (k/20 per block, by smallest confidence gap)

Datasets: synthetic (200 cases), NHAMCS (1000 cases)
"""

import json
import sys
import time
import numpy as np
from copy import deepcopy
from pathlib import Path
from dataclasses import dataclass, field, asdict
from collections import defaultdict

try:
    from gae import build_profile_scorer
except ImportError:
    print("ERROR: pip install graph-attention-engine")
    sys.exit(1)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    spread = z * np.sqrt((p * (1 - p) + z**2 / (4 * n)) / n) / denom
    return (max(0.0, centre - spread), min(1.0, centre + spread))


def factors_to_array(case: dict, factor_key: str, factor_names: list | None = None) -> np.ndarray:
    raw = case[factor_key]
    if isinstance(raw, list):
        return np.array(raw, dtype=np.float64)
    elif isinstance(raw, dict):
        if factor_names is None:
            factor_names = sorted(raw.keys())
        return np.array([raw.get(f, 0.5) for f in factor_names], dtype=np.float64)
    else:
        raise TypeError(f"Unexpected factors type: {type(raw)}")


def macro_recall(confusion: dict, actions: list) -> float:
    """Mean recall across actions with >0 true cases."""
    recalls = []
    for act in actions:
        total = sum(confusion.get(act, {}).values())
        if total > 0:
            correct = confusion.get(act, {}).get(act, 0)
            recalls.append(correct / total)
    return np.mean(recalls) if recalls else 0.0


def per_action_recall(confusion: dict, actions: list) -> dict:
    result = {}
    for act in actions:
        total = sum(confusion.get(act, {}).values())
        correct = confusion.get(act, {}).get(act, 0)
        result[act] = {"correct": correct, "total": total,
                       "recall": round(correct / total, 4) if total > 0 else None}
    return result


def build_confusion(true_actions: list, pred_actions: list, actions: list) -> dict:
    conf = {a: {b: 0 for b in actions} for a in actions}
    for t, p in zip(true_actions, pred_actions):
        conf[t][p] += 1
    return conf


# ---------------------------------------------------------------------------
# Dataset preparation
# ---------------------------------------------------------------------------
def prepare_dataset(data: list[dict], seed: int, warmup_size: int,
                    stream_size: int, panel_size: int,
                    factor_key: str, action_key: str):
    """Split data into warmup, stream, and locked panel."""
    rng = np.random.RandomState(seed)

    # Stratified split: panel first, then warmup + stream from remainder
    by_cat = defaultdict(list)
    for item in data:
        by_cat[item["category"]].append(item)

    panel_ids = set()
    for cat, items in by_cat.items():
        shuffled = list(items)
        rng.shuffle(shuffled)
        n_panel = max(1, round(len(items) * panel_size / len(data)))
        for item in shuffled[:n_panel]:
            panel_ids.add(item["id"])

    panel = [s for s in data if s["id"] in panel_ids]
    remainder = [s for s in data if s["id"] not in panel_ids]
    rng.shuffle(remainder)

    warmup = remainder[:warmup_size]
    stream = remainder[warmup_size:warmup_size + stream_size]

    return warmup, stream, panel[:panel_size]


# ---------------------------------------------------------------------------
# Scorer initialization from warmup
# ---------------------------------------------------------------------------
def warmup_scorer(warmup: list[dict], categories: list[str], actions: list[str],
                  n_factors: int, factor_key: str, action_key: str,
                  factor_names: list | None = None):
    """Build scorer from uniform centroids, train on warmup data."""
    centroids = {cat: {act: [0.5] * n_factors for act in actions} for cat in categories}
    scorer = build_profile_scorer(categories, actions, centroids, n_factors=n_factors)

    for case in warmup:
        f = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        true_idx = actions.index(case[action_key])
        result = scorer.score(f, category_index=cat_idx)
        scorer.update(
            f=f,
            category_index=cat_idx,
            action_index=result.action_index,
            correct=(result.action_index == true_idx),
        )
    return scorer


# ---------------------------------------------------------------------------
# Evaluate on locked panel
# ---------------------------------------------------------------------------
def evaluate_panel(scorer, panel: list[dict], categories: list[str],
                   actions: list[str], factor_key: str, action_key: str,
                   factor_names: list | None = None) -> dict:
    true_acts = []
    pred_acts = []
    for case in panel:
        f = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        result = scorer.score(f, category_index=cat_idx)
        true_acts.append(case[action_key])
        pred_acts.append(actions[result.action_index])

    confusion = build_confusion(true_acts, pred_acts, actions)
    correct = sum(1 for t, p in zip(true_acts, pred_acts) if t == p)
    return {
        "accuracy": round(correct / len(panel), 4),
        "macro_recall": round(macro_recall(confusion, actions), 4),
        "per_action": per_action_recall(confusion, actions),
        "confusion": confusion,
        "correct": correct,
        "total": len(panel),
    }


# ---------------------------------------------------------------------------
# Run one arm
# ---------------------------------------------------------------------------
def run_arm(arm_name: str, scorer, stream: list[dict], panel: list[dict],
            categories: list[str], actions: list[str], n_factors: int,
            factor_key: str, action_key: str, factor_names: list | None,
            block_size: int = 20, review_budget: int = 20,
            selection: str = "all", seed: int = 0) -> dict:
    """
    Run one arm through the stream.
    selection: "all" (B), "random" (C), "targeted" (D), "none" (A)
    """
    rng = np.random.RandomState(seed + 1000)  # Different from split seed

    # Track metrics
    stream_preds = []
    stream_true = []
    reviews_requested = 0
    updates_applied = 0
    corrections = 0
    degradations = 0
    checkpoints = []

    # Process in blocks
    n_blocks = len(stream) // block_size
    for b in range(n_blocks):
        block = stream[b * block_size: (b + 1) * block_size]

        # Step 1: Score ALL cases in block BEFORE any feedback
        block_results = []
        for case in block:
            f = factors_to_array(case, factor_key, factor_names)
            cat_idx = categories.index(case["category"])
            true_idx = actions.index(case[action_key])
            result = scorer.score(f, category_index=cat_idx)

            block_results.append({
                "case": case,
                "factors": f,
                "cat_idx": cat_idx,
                "true_idx": true_idx,
                "pred_idx": result.action_index,
                "confidence": result.confidence,
                "gap": result.confidence_gap if hasattr(result, 'confidence_gap') else
                       (result.probabilities[0] - result.probabilities[1]
                        if len(result.probabilities) > 1 else result.confidence),
                "correct": result.action_index == true_idx,
            })

            stream_preds.append(actions[result.action_index])
            stream_true.append(case[action_key])

        # Step 2: Select which cases to review
        if selection == "none":
            selected_indices = []
        elif selection == "all":
            selected_indices = list(range(len(block_results)))
        elif selection == "random":
            k = min(review_budget, len(block_results))
            selected_indices = sorted(rng.choice(len(block_results), k, replace=False).tolist())
        elif selection == "targeted":
            # Select k cases with smallest confidence gap
            k = min(review_budget, len(block_results))
            gaps = [(i, br["gap"]) for i, br in enumerate(block_results)]
            gaps.sort(key=lambda x: x[1])
            selected_indices = sorted([g[0] for g in gaps[:k]])
        else:
            selected_indices = []

        reviews_requested += len(selected_indices)

        # Step 3: Apply updates only for selected cases, in original order
        if selection != "none":
            for idx in selected_indices:
                br = block_results[idx]
                scorer.update(
                    f=br["factors"],
                    category_index=br["cat_idx"],
                    action_index=br["pred_idx"],
                    correct=br["correct"],
                )
                updates_applied += 1

        # Checkpoint: evaluate panel after this block
        panel_eval = evaluate_panel(scorer, panel, categories, actions,
                                    factor_key, action_key, factor_names)
        checkpoints.append({
            "block": b + 1,
            "cumulative_decisions": (b + 1) * block_size,
            "cumulative_reviews": reviews_requested,
            "panel_accuracy": panel_eval["accuracy"],
            "panel_macro_recall": panel_eval["macro_recall"],
        })

    # Final panel evaluation
    final_panel = evaluate_panel(scorer, panel, categories, actions,
                                 factor_key, action_key, factor_names)

    # Stream metrics
    stream_correct = sum(1 for t, p in zip(stream_true, stream_preds) if t == p)
    stream_confusion = build_confusion(stream_true, stream_preds, actions)

    return {
        "arm": arm_name,
        "selection": selection,
        "review_budget_per_block": review_budget,
        "total_reviews": reviews_requested,
        "total_updates": updates_applied,
        "stream_accuracy": round(stream_correct / len(stream_true), 4) if stream_true else 0,
        "stream_macro_recall": round(macro_recall(stream_confusion, actions), 4),
        "panel": final_panel,
        "checkpoints": checkpoints,
        "stream_confusion": stream_confusion,
    }


# ---------------------------------------------------------------------------
# Bootstrap CI for paired differences
# ---------------------------------------------------------------------------
def bootstrap_paired_diff(panel_a: list, panel_b: list, n_boot: int = 2000, seed: int = 42):
    """Bootstrap 95% CI for difference in accuracy on paired panel predictions."""
    rng = np.random.RandomState(seed)
    n = len(panel_a)
    diffs = []
    for _ in range(n_boot):
        idx = rng.choice(n, n, replace=True)
        acc_a = np.mean([panel_a[i] for i in idx])
        acc_b = np.mean([panel_b[i] for i in idx])
        diffs.append(acc_b - acc_a)
    return round(np.percentile(diffs, 2.5), 4), round(np.percentile(diffs, 97.5), 4)


# ---------------------------------------------------------------------------
# Full experiment on one dataset
# ---------------------------------------------------------------------------
def run_dataset_experiment(data: list[dict], categories: list[str], actions: list[str],
                           n_factors: int, factor_key: str, action_key: str,
                           factor_names: list | None, dataset_name: str,
                           warmup_size: int, stream_size: int, panel_size: int,
                           seeds: list[int], review_budgets: list[int] = [2, 5, 10]):
    print(f"\n{'='*60}")
    print(f"Dataset: {dataset_name} ({len(data)} cases)")
    print(f"Warmup={warmup_size}, Stream={stream_size}, Panel={panel_size}")
    print(f"Seeds: {seeds}, Review budgets: {review_budgets}")
    print(f"{'='*60}")

    all_results = {budget: [] for budget in review_budgets}
    all_results["full"] = []

    for seed in seeds:
        warmup, stream, panel = prepare_dataset(
            data, seed, warmup_size, stream_size, panel_size,
            factor_key, action_key,
        )

        if len(stream) < 20:
            print(f"  Seed {seed}: stream too small ({len(stream)}), skipping")
            continue

        # Build shared warm-start checkpoint
        base_scorer = warmup_scorer(warmup, categories, actions, n_factors,
                                     factor_key, action_key, factor_names)

        # Evaluate warm-start baseline on panel
        warmup_panel = evaluate_panel(base_scorer, panel, categories, actions,
                                       factor_key, action_key, factor_names)

        # Clone for each arm
        # A: Frozen
        scorer_a = deepcopy(base_scorer)
        scorer_a.freeze()
        arm_a = run_arm("A_frozen", scorer_a, stream, panel, categories, actions,
                        n_factors, factor_key, action_key, factor_names,
                        review_budget=0, selection="none", seed=seed)

        # B: Full feedback (20/20)
        scorer_b = deepcopy(base_scorer)
        arm_b = run_arm("B_full", scorer_b, stream, panel, categories, actions,
                        n_factors, factor_key, action_key, factor_names,
                        review_budget=20, selection="all", seed=seed)

        seed_result = {
            "seed": seed,
            "warmup_panel": warmup_panel,
            "A_frozen": arm_a,
            "B_full": arm_b,
        }

        # C and D at each budget
        for k in review_budgets:
            scorer_c = deepcopy(base_scorer)
            arm_c = run_arm(f"C_random_{k}", scorer_c, stream, panel, categories, actions,
                            n_factors, factor_key, action_key, factor_names,
                            review_budget=k, selection="random", seed=seed)

            scorer_d = deepcopy(base_scorer)
            arm_d = run_arm(f"D_targeted_{k}", scorer_d, stream, panel, categories, actions,
                            n_factors, factor_key, action_key, factor_names,
                            review_budget=k, selection="targeted", seed=seed)

            seed_result[f"C_random_{k}"] = arm_c
            seed_result[f"D_targeted_{k}"] = arm_d

        all_results["full"].append(seed_result)

        # Print seed summary
        b_vs_a = arm_b["panel"]["macro_recall"] - arm_a["panel"]["macro_recall"]
        print(f"  Seed {seed}: A(frozen)={arm_a['panel']['macro_recall']*100:.1f}% "
              f"B(full)={arm_b['panel']['macro_recall']*100:.1f}% "
              f"delta=+{b_vs_a*100:.1f}pp "
              f"C5={seed_result['C_random_5']['panel']['macro_recall']*100:.1f}% "
              f"D5={seed_result['D_targeted_5']['panel']['macro_recall']*100:.1f}%")

    # Aggregate across seeds
    results = all_results["full"]
    if not results:
        print("  No valid seeds!")
        return {}

    n_seeds = len(results)

    print(f"\n--- SUMMARY ({dataset_name}, {n_seeds} seeds) ---")

    # B vs A (learning vs frozen)
    a_recalls = [r["A_frozen"]["panel"]["macro_recall"] for r in results]
    b_recalls = [r["B_full"]["panel"]["macro_recall"] for r in results]
    print(f"\n  B vs A (learning helps?):")
    print(f"    A (frozen):       {np.mean(a_recalls)*100:.1f}% ± {np.std(a_recalls)*100:.1f}%")
    print(f"    B (full feedback): {np.mean(b_recalls)*100:.1f}% ± {np.std(b_recalls)*100:.1f}%")
    print(f"    Delta:            +{(np.mean(b_recalls)-np.mean(a_recalls))*100:.1f} pp")

    # D vs C at k=5 (targeting vs random)
    c5_recalls = [r["C_random_5"]["panel"]["macro_recall"] for r in results]
    d5_recalls = [r["D_targeted_5"]["panel"]["macro_recall"] for r in results]
    print(f"\n  D vs C at k=5 (targeting helps?):")
    print(f"    C (random 5/20):   {np.mean(c5_recalls)*100:.1f}% ± {np.std(c5_recalls)*100:.1f}%")
    print(f"    D (targeted 5/20): {np.mean(d5_recalls)*100:.1f}% ± {np.std(d5_recalls)*100:.1f}%")
    print(f"    Delta:             +{(np.mean(d5_recalls)-np.mean(c5_recalls))*100:.1f} pp")

    # D vs B (fewer reviews cost?)
    print(f"\n  D vs B (fewer reviews cost?):")
    print(f"    B (20/20 = {int(np.mean([r['B_full']['total_reviews'] for r in results]))} reviews): "
          f"{np.mean(b_recalls)*100:.1f}%")
    print(f"    D (5/20 = {int(np.mean([r['D_targeted_5']['total_reviews'] for r in results]))} reviews):  "
          f"{np.mean(d5_recalls)*100:.1f}%")
    gap = (np.mean(b_recalls) - np.mean(d5_recalls)) * 100
    print(f"    Cost of fewer reviews: {gap:.1f} pp")

    # Cost-quality curve
    print(f"\n  Cost-quality curve (panel macro recall):")
    print(f"    {'Budget':>8} {'Random':>10} {'Targeted':>10} {'Delta':>8}")
    for k in review_budgets:
        c_r = [r[f"C_random_{k}"]["panel"]["macro_recall"] for r in results]
        d_r = [r[f"D_targeted_{k}"]["panel"]["macro_recall"] for r in results]
        delta = (np.mean(d_r) - np.mean(c_r)) * 100
        print(f"    {k:>5}/20  {np.mean(c_r)*100:>8.1f}%  {np.mean(d_r)*100:>8.1f}%  {delta:>+6.1f}pp")
    print(f"    {'20/20':>8}  {np.mean(b_recalls)*100:>8.1f}%  {'—':>10}  {'—':>8}")

    # Per-action recall for best arm (B)
    print(f"\n  Per-action recall (B, full feedback, mean across seeds):")
    for act in actions:
        recalls_act = []
        for r in results:
            par = r["B_full"]["panel"]["per_action"].get(act, {})
            if par and par.get("recall") is not None:
                recalls_act.append(par["recall"])
        if recalls_act:
            print(f"    {act:>20}: {np.mean(recalls_act)*100:.1f}%")

    # Escalation safety
    if "escalate" in actions:
        print(f"\n  Escalation recall comparison:")
        for arm_key, label in [("A_frozen", "Frozen"), ("B_full", "Full"),
                                ("C_random_5", "Random 5"), ("D_targeted_5", "Targeted 5")]:
            esc_recalls = []
            for r in results:
                par = r[arm_key]["panel"]["per_action"].get("escalate", {})
                if par and par.get("recall") is not None:
                    esc_recalls.append(par["recall"])
            if esc_recalls:
                print(f"    {label:>15}: {np.mean(esc_recalls)*100:.1f}%")

    # Find case example (seed 0)
    if results:
        r0 = results[0]
        # Compare A vs B checkpoints for a correction example
        a_cps = r0["A_frozen"]["checkpoints"]
        b_cps = r0["B_full"]["checkpoints"]
        if a_cps and b_cps:
            best_delta_block = max(range(len(b_cps)),
                                   key=lambda i: b_cps[i]["panel_macro_recall"] - a_cps[i]["panel_macro_recall"])
            print(f"\n  Largest panel gap (seed 0): block {best_delta_block+1}, "
                  f"frozen={a_cps[best_delta_block]['panel_macro_recall']*100:.1f}% "
                  f"learning={b_cps[best_delta_block]['panel_macro_recall']*100:.1f}%")

    return {
        "dataset": dataset_name,
        "seeds": seeds,
        "n_cases": len(data),
        "warmup": warmup_size,
        "stream": stream_size,
        "panel": panel_size,
        "results": [
            {k: v if not isinstance(v, dict) or "checkpoints" not in str(v)
             else {kk: vv for kk, vv in v.items()} for k, v in r.items()}
            for r in results
        ],
        "summary": {
            "A_frozen_mean": round(np.mean(a_recalls), 4),
            "B_full_mean": round(np.mean(b_recalls), 4),
            "C5_random_mean": round(np.mean(c5_recalls), 4),
            "D5_targeted_mean": round(np.mean(d5_recalls), 4),
            "B_vs_A_pp": round((np.mean(b_recalls) - np.mean(a_recalls)) * 100, 1),
            "D5_vs_C5_pp": round((np.mean(d5_recalls) - np.mean(c5_recalls)) * 100, 1),
            "B_vs_D5_pp": round((np.mean(b_recalls) - np.mean(d5_recalls)) * 100, 1),
        },
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    seeds = list(range(10))
    t0 = time.time()

    # ── Synthetic ──
    synth_path = Path("synthetic_clinical_200.json")
    if not synth_path.exists():
        print(f"ERROR: {synth_path} not found")
        sys.exit(1)

    synth_data = json.loads(synth_path.read_text())
    synth_categories = sorted(set(s["category"] for s in synth_data))
    synth_actions = ["discharge", "monitor", "escalate", "refer_specialist"]
    synth_n_factors = len(synth_data[0]["gt_factors"])

    synth_out = run_dataset_experiment(
        synth_data, synth_categories, synth_actions, synth_n_factors,
        factor_key="gt_factors", action_key="physician_action",
        factor_names=None, dataset_name="synthetic",
        warmup_size=40, stream_size=100, panel_size=60,
        seeds=seeds,
    )

    # ── NHAMCS ──
    nhamcs_path = Path("nhamcs_clinical_1000.json")
    nhamcs_out = None
    if nhamcs_path.exists():
        nhamcs_data = json.loads(nhamcs_path.read_text())
        nhamcs_categories = sorted(set(s["category"] for s in nhamcs_data))
        nhamcs_actions = sorted(set(s["physician_action"] for s in nhamcs_data))
        raw_f = nhamcs_data[0].get("gt_factors", nhamcs_data[0].get("factors"))
        if isinstance(raw_f, dict):
            nhamcs_factor_names = sorted(raw_f.keys())
            nhamcs_n_factors = len(nhamcs_factor_names)
            nhamcs_fkey = "gt_factors" if "gt_factors" in nhamcs_data[0] else "factors"
        else:
            nhamcs_factor_names = None
            nhamcs_n_factors = len(raw_f)
            nhamcs_fkey = "gt_factors" if "gt_factors" in nhamcs_data[0] else "factors"

        nhamcs_out = run_dataset_experiment(
            nhamcs_data, nhamcs_categories, nhamcs_actions, nhamcs_n_factors,
            factor_key=nhamcs_fkey, action_key="physician_action",
            factor_names=nhamcs_factor_names, dataset_name="NHAMCS",
            warmup_size=100, stream_size=600, panel_size=300,
            seeds=seeds,
        )
    else:
        print(f"\n--- NHAMCS not found, skipping ---")

    # ── Save ──
    output = {"synthetic": synth_out}
    if nhamcs_out:
        output["nhamcs"] = nhamcs_out

    out_path = Path("exp_expert_feedback_results.json")
    out_path.write_text(json.dumps(output, indent=2, default=str))

    elapsed = time.time() - t0
    print(f"\nSaved to {out_path}")
    print(f"Total time: {elapsed:.1f}s")
    print("\nDone.")


if __name__ == "__main__":
    main()
