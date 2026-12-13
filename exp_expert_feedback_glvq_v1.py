"""
EXP-FEEDBACK-GLVQ: Expert feedback experiment with GLVQScorer on NHAMCS.
Same 4-arm design as the ProfileScorer version, but using GLVQ with
5 prototypes and 3.5:1 penalty — the architecture that actually learns on NHAMCS.
"""

import json
import sys
import time
import numpy as np
from copy import deepcopy
from pathlib import Path
from collections import defaultdict

try:
    from gae import GLVQScorer, build_glvq_scorer
except ImportError:
    print("ERROR: pip install graph-attention-engine>=0.11.0")
    sys.exit(1)


def factors_to_array(case, factor_key, factor_names=None):
    raw = case[factor_key]
    if isinstance(raw, list):
        return np.array(raw, dtype=np.float64)
    elif isinstance(raw, dict):
        if factor_names is None:
            factor_names = sorted(raw.keys())
        return np.array([raw.get(f, 0.5) for f in factor_names], dtype=np.float64)
    else:
        raise TypeError(f"Unexpected: {type(raw)}")


def build_glvq(categories, actions, n_factors, n_prototypes=5, penalty_ratio=3.5):
    rng = np.random.RandomState(42)
    centroids = {}
    for cat in categories:
        centroids[cat] = {}
        for act in actions:
            protos = []
            for _ in range(n_prototypes):
                proto = 0.5 + rng.randn(n_factors) * 0.1
                proto = np.clip(proto, 0.0, 1.0)
                protos.append(proto.tolist())
            centroids[cat][act] = protos
    return build_glvq_scorer(categories, actions, centroids,
                              n_factors=n_factors, penalty_ratio=penalty_ratio)


def macro_recall(confusion, actions):
    recalls = []
    for act in actions:
        total = sum(confusion.get(act, {}).values())
        if total > 0:
            correct = confusion.get(act, {}).get(act, 0)
            recalls.append(correct / total)
    return np.mean(recalls) if recalls else 0.0


def build_confusion(true_acts, pred_acts, actions):
    conf = {a: {b: 0 for b in actions} for a in actions}
    for t, p in zip(true_acts, pred_acts):
        conf[t][p] += 1
    return conf


def per_action_recall(confusion, actions):
    result = {}
    for act in actions:
        total = sum(confusion.get(act, {}).values())
        correct = confusion.get(act, {}).get(act, 0)
        result[act] = {"correct": correct, "total": total,
                       "recall": round(correct / total, 4) if total > 0 else None}
    return result


def evaluate_panel(scorer, panel, categories, actions, factor_key, factor_names):
    true_acts, pred_acts = [], []
    for case in panel:
        f = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        result = scorer.score(f, category_index=cat_idx)
        true_acts.append(case["physician_action"])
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


def prepare_dataset(data, seed, warmup_size, stream_size, panel_size):
    rng = np.random.RandomState(seed)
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


def warmup_glvq(warmup, categories, actions, n_factors, factor_key, factor_names,
                n_prototypes=5, penalty_ratio=3.5):
    scorer = build_glvq(categories, actions, n_factors, n_prototypes, penalty_ratio)
    for case in warmup:
        f = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        true_idx = actions.index(case["physician_action"])
        result = scorer.score(f, category_index=cat_idx)
        scorer.update(f, category_index=cat_idx,
                      action_index=result.action_index,
                      correct=(result.action_index == true_idx))
    return scorer


def run_arm(arm_name, scorer, stream, panel, categories, actions,
            factor_key, factor_names, block_size=20, review_budget=20,
            selection="all", seed=0):
    rng = np.random.RandomState(seed + 1000)
    reviews_requested = 0
    updates_applied = 0
    checkpoints = []

    n_blocks = len(stream) // block_size
    for b in range(n_blocks):
        block = stream[b * block_size: (b + 1) * block_size]

        # Score ALL before feedback
        block_results = []
        for case in block:
            f = factors_to_array(case, factor_key, factor_names)
            cat_idx = categories.index(case["category"])
            true_idx = actions.index(case["physician_action"])
            result = scorer.score(f, category_index=cat_idx)
            gap = (result.probabilities[0] - result.probabilities[1]
                   if len(result.probabilities) > 1 else result.confidence)
            block_results.append({
                "factors": f, "cat_idx": cat_idx, "true_idx": true_idx,
                "pred_idx": result.action_index, "gap": gap,
                "correct": result.action_index == true_idx,
            })

        # Select
        if selection == "none":
            selected = []
        elif selection == "all":
            selected = list(range(len(block_results)))
        elif selection == "random":
            k = min(review_budget, len(block_results))
            selected = sorted(rng.choice(len(block_results), k, replace=False).tolist())
        elif selection == "targeted":
            k = min(review_budget, len(block_results))
            gaps = [(i, br["gap"]) for i, br in enumerate(block_results)]
            gaps.sort(key=lambda x: x[1])
            selected = sorted([g[0] for g in gaps[:k]])
        else:
            selected = []

        reviews_requested += len(selected)

        # Update
        if selection != "none":
            for idx in selected:
                br = block_results[idx]
                scorer.update(br["factors"], category_index=br["cat_idx"],
                              action_index=br["pred_idx"],
                              correct=br["correct"])
                updates_applied += 1

        # Checkpoint
        panel_eval = evaluate_panel(scorer, panel, categories, actions,
                                     factor_key, factor_names)
        checkpoints.append({
            "block": b + 1,
            "cumulative_reviews": reviews_requested,
            "panel_accuracy": panel_eval["accuracy"],
            "panel_macro_recall": panel_eval["macro_recall"],
        })

    final = evaluate_panel(scorer, panel, categories, actions, factor_key, factor_names)
    return {
        "arm": arm_name, "selection": selection,
        "review_budget_per_block": review_budget,
        "total_reviews": reviews_requested,
        "panel": final, "checkpoints": checkpoints,
    }


def main():
    seeds = list(range(10))
    penalty_ratio = 3.5
    n_prototypes = 5
    t0 = time.time()

    nhamcs_path = Path("nhamcs_clinical_1000.json")
    if not nhamcs_path.exists():
        print("ERROR: nhamcs_clinical_1000.json not found")
        sys.exit(1)

    data = json.loads(nhamcs_path.read_text())
    categories = sorted(set(s["category"] for s in data))
    actions = sorted(set(s["physician_action"] for s in data))
    fkey = "gt_factors" if "gt_factors" in data[0] else "factors"
    raw_f = data[0][fkey]
    if isinstance(raw_f, dict):
        factor_names = sorted(raw_f.keys())
        n_factors = len(factor_names)
    else:
        factor_names = None
        n_factors = len(raw_f)

    print("=" * 70)
    print(f"EXP-FEEDBACK-GLVQ: Expert Feedback with GLVQ on NHAMCS")
    print(f"{len(data)} cases, {n_prototypes} prototypes, {penalty_ratio}:1 penalty")
    print(f"Warmup=100, Stream=600, Panel=300, 10 seeds")
    print(f"Actions: {actions}")
    print("=" * 70)

    review_budgets = [2, 5, 10]
    all_results = []

    for seed in seeds:
        warmup, stream, panel = prepare_dataset(data, seed, 100, 600, 300)
        if len(stream) < 20:
            print(f"  Seed {seed}: stream too small, skipping")
            continue

        base = warmup_glvq(warmup, categories, actions, n_factors,
                            fkey, factor_names, n_prototypes, penalty_ratio)

        # A: Frozen
        sa = deepcopy(base); sa.freeze()
        arm_a = run_arm("A_frozen", sa, stream, panel, categories, actions,
                        fkey, factor_names, review_budget=0, selection="none", seed=seed)

        # B: Full
        sb = deepcopy(base)
        arm_b = run_arm("B_full", sb, stream, panel, categories, actions,
                        fkey, factor_names, review_budget=20, selection="all", seed=seed)

        seed_result = {"seed": seed, "A_frozen": arm_a, "B_full": arm_b}

        for k in review_budgets:
            sc = deepcopy(base)
            arm_c = run_arm(f"C_random_{k}", sc, stream, panel, categories, actions,
                            fkey, factor_names, review_budget=k, selection="random", seed=seed)
            sd = deepcopy(base)
            arm_d = run_arm(f"D_targeted_{k}", sd, stream, panel, categories, actions,
                            fkey, factor_names, review_budget=k, selection="targeted", seed=seed)
            seed_result[f"C_random_{k}"] = arm_c
            seed_result[f"D_targeted_{k}"] = arm_d

        all_results.append(seed_result)

        b_vs_a = arm_b["panel"]["macro_recall"] - arm_a["panel"]["macro_recall"]
        print(f"  Seed {seed}: A={arm_a['panel']['macro_recall']*100:.1f}% "
              f"B={arm_b['panel']['macro_recall']*100:.1f}% "
              f"delta={b_vs_a*100:+.1f}pp "
              f"C5={seed_result['C_random_5']['panel']['macro_recall']*100:.1f}% "
              f"D5={seed_result['D_targeted_5']['panel']['macro_recall']*100:.1f}%")

    # Summary
    a_r = [r["A_frozen"]["panel"]["macro_recall"] for r in all_results]
    b_r = [r["B_full"]["panel"]["macro_recall"] for r in all_results]
    c5_r = [r["C_random_5"]["panel"]["macro_recall"] for r in all_results]
    d5_r = [r["D_targeted_5"]["panel"]["macro_recall"] for r in all_results]

    print(f"\n--- SUMMARY (GLVQ, {penalty_ratio}:1, {n_prototypes} proto, {len(all_results)} seeds) ---")
    print(f"\n  B vs A (learning helps?):")
    print(f"    A (frozen):        {np.mean(a_r)*100:.1f}% ± {np.std(a_r)*100:.1f}%")
    print(f"    B (full feedback): {np.mean(b_r)*100:.1f}% ± {np.std(b_r)*100:.1f}%")
    print(f"    Delta:             {(np.mean(b_r)-np.mean(a_r))*100:+.1f} pp")

    print(f"\n  D vs C at k=5 (targeting helps?):")
    print(f"    C (random 5/20):   {np.mean(c5_r)*100:.1f}% ± {np.std(c5_r)*100:.1f}%")
    print(f"    D (targeted 5/20): {np.mean(d5_r)*100:.1f}% ± {np.std(d5_r)*100:.1f}%")
    print(f"    Delta:             {(np.mean(d5_r)-np.mean(c5_r))*100:+.1f} pp")

    print(f"\n  D vs B (fewer reviews cost?):")
    print(f"    B (20/20): {np.mean(b_r)*100:.1f}%")
    print(f"    D (5/20):  {np.mean(d5_r)*100:.1f}%")
    print(f"    Gap:       {(np.mean(b_r)-np.mean(d5_r))*100:.1f} pp")

    print(f"\n  Cost-quality curve:")
    print(f"    {'Budget':>8} {'Random':>10} {'Targeted':>10} {'Delta':>8}")
    for k in review_budgets:
        cr = [r[f"C_random_{k}"]["panel"]["macro_recall"] for r in all_results]
        dr = [r[f"D_targeted_{k}"]["panel"]["macro_recall"] for r in all_results]
        print(f"    {k:>5}/20  {np.mean(cr)*100:>8.1f}%  {np.mean(dr)*100:>8.1f}%  "
              f"{(np.mean(dr)-np.mean(cr))*100:>+6.1f}pp")
    print(f"    {'20/20':>8}  {np.mean(b_r)*100:>8.1f}%  {'—':>10}  {'—':>8}")

    # Per-action recall
    print(f"\n  Per-action recall (B, full feedback):")
    for act in actions:
        vals = [r["B_full"]["panel"]["per_action"].get(act, {}).get("recall")
                for r in all_results]
        vals = [v for v in vals if v is not None]
        if vals:
            print(f"    {act:>15}: {np.mean(vals)*100:.1f}%")

    # Escalation comparison
    if "escalate" in actions:
        print(f"\n  Escalation recall:")
        for key, label in [("A_frozen","Frozen"), ("B_full","Full"),
                           ("C_random_5","Random 5"), ("D_targeted_5","Targeted 5")]:
            vals = [r[key]["panel"]["per_action"].get("escalate",{}).get("recall")
                    for r in all_results]
            vals = [v for v in vals if v is not None]
            if vals:
                print(f"    {label:>15}: {np.mean(vals)*100:.1f}%")

    # Save
    output = {
        "experiment": "EXP-FEEDBACK-GLVQ",
        "scorer": "GLVQScorer", "penalty": penalty_ratio, "prototypes": n_prototypes,
        "summary": {
            "A_frozen": round(np.mean(a_r), 4), "B_full": round(np.mean(b_r), 4),
            "C5_random": round(np.mean(c5_r), 4), "D5_targeted": round(np.mean(d5_r), 4),
            "B_vs_A_pp": round((np.mean(b_r)-np.mean(a_r))*100, 1),
            "D5_vs_C5_pp": round((np.mean(d5_r)-np.mean(c5_r))*100, 1),
        },
        "results": all_results,
    }
    out_path = Path("exp_expert_feedback_glvq_results.json")
    out_path.write_text(json.dumps(output, indent=2, default=str))
    print(f"\nSaved to {out_path} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
