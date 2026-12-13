"""
EXP-N3: GLVQ Frozen vs Learning on NHAMCS
Same design as EXP-N2 but using GLVQScorer with 5 prototypes per action
and the 3.5:1 escalation penalty — the architecture that reached 76.5%.

ProfileScorer learning HURT on NHAMCS (-3.4 pp) because single centroids
can't capture sub-populations. GLVQ with multi-prototype competitive
learning should show a positive delta.
"""

import json
import sys
import time
import numpy as np
from copy import deepcopy
from pathlib import Path
from dataclasses import dataclass, field, asdict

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


def wilson_ci(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z**2 / n
    c = (p + z**2 / (2*n)) / d
    s = z * np.sqrt((p*(1-p) + z**2/(4*n)) / n) / d
    return (max(0, c-s), min(1, c+s))


def stratified_split(data, seed, test_frac=0.3):
    rng = np.random.RandomState(seed)
    by_cat = {}
    for item in data:
        by_cat.setdefault(item["category"], []).append(item)
    test_ids = set()
    for cat, items in by_cat.items():
        shuffled = list(items)
        rng.shuffle(shuffled)
        n_test = round(len(items) * test_frac)
        for item in shuffled[:n_test]:
            test_ids.add(item["id"])
    train = [s for s in data if s["id"] not in test_ids]
    test = [s for s in data if s["id"] in test_ids]
    rng.shuffle(train)
    return train, test


def build_glvq(categories, actions, n_factors, n_prototypes=5, penalty_ratio=3.5):
    """Build GLVQScorer with uniform initial prototypes."""
    # Create initial prototypes — slightly randomized around 0.5
    rng = np.random.RandomState(42)
    centroids = {}
    for cat in categories:
        centroids[cat] = {}
        for act in actions:
            # n_prototypes per action, each slightly different
            protos = []
            for p in range(n_prototypes):
                proto = 0.5 + rng.randn(n_factors) * 0.1
                proto = np.clip(proto, 0.0, 1.0)
                protos.append(proto.tolist())
            centroids[cat][act] = protos

    return build_glvq_scorer(
        categories, actions, centroids,
        n_factors=n_factors,
        penalty_ratio=penalty_ratio,
    )


def evaluate_panel(scorer, panel, categories, actions, factor_key, factor_names):
    correct = 0
    per_action = {a: {"tp": 0, "total": 0} for a in actions}
    missed_esc = 0
    total_esc = 0

    for case in panel:
        f = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        true_idx = actions.index(case["physician_action"])
        result = scorer.score(f, category_index=cat_idx)

        pred_correct = result.action_index == true_idx
        if pred_correct:
            correct += 1
        per_action[case["physician_action"]]["total"] += 1
        if pred_correct:
            per_action[case["physician_action"]]["tp"] += 1

        if case["physician_action"] == "escalate":
            total_esc += 1
            if not pred_correct:
                missed_esc += 1

    n = len(panel)
    recalls = {}
    for act in actions:
        t = per_action[act]["total"]
        recalls[act] = round(per_action[act]["tp"] / t, 4) if t > 0 else None

    return {
        "accuracy": round(correct / n, 4),
        "correct": correct,
        "total": n,
        "per_action_recall": recalls,
        "escalation_sensitivity": round(1 - missed_esc / total_esc, 4) if total_esc > 0 else None,
        "missed_escalations": missed_esc,
        "total_escalations": total_esc,
    }


def run_one_seed(data, categories, actions, n_factors, factor_key,
                 factor_names, seed, penalty_ratio=3.5, n_prototypes=5,
                 checkpoint_every=50):
    train, test = stratified_split(data, seed)

    # Build two identical GLVQ scorers
    frozen = build_glvq(categories, actions, n_factors, n_prototypes, penalty_ratio)
    learning = build_glvq(categories, actions, n_factors, n_prototypes, penalty_ratio)

    # Warm up both on first 100 cases
    warmup_n = min(100, len(train) // 3)
    warmup = train[:warmup_n]
    stream = train[warmup_n:]

    for case in warmup:
        f = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        true_idx = actions.index(case["physician_action"])

        r_f = frozen.score(f, category_index=cat_idx)
        r_l = learning.score(f, category_index=cat_idx)

        frozen.update(f, category_index=cat_idx,
                      action_index=r_f.action_index,
                      correct=(r_f.action_index == true_idx))
        learning.update(f, category_index=cat_idx,
                        action_index=r_l.action_index,
                        correct=(r_l.action_index == true_idx))

    # Freeze the frozen scorer
    frozen.freeze()

    # Evaluate at warmup
    warmup_eval_f = evaluate_panel(frozen, test, categories, actions, factor_key, factor_names)
    warmup_eval_l = evaluate_panel(learning, test, categories, actions, factor_key, factor_names)

    # Stream: score and learn
    corrections = 0
    degradations = 0
    both_right = 0
    both_wrong = 0
    checkpoints = [{
        "decisions": 0,
        "frozen_acc": warmup_eval_f["accuracy"],
        "learning_acc": warmup_eval_l["accuracy"],
        "frozen_esc_sens": warmup_eval_f["escalation_sensitivity"],
        "learning_esc_sens": warmup_eval_l["escalation_sensitivity"],
    }]

    for i, case in enumerate(stream):
        f = factors_to_array(case, factor_key, factor_names)
        cat_idx = categories.index(case["category"])
        true_idx = actions.index(case["physician_action"])

        r_f = frozen.score(f, category_index=cat_idx)
        r_l = learning.score(f, category_index=cat_idx)

        f_correct = r_f.action_index == true_idx
        l_correct = r_l.action_index == true_idx

        if not f_correct and l_correct:
            corrections += 1
        elif f_correct and not l_correct:
            degradations += 1
        elif f_correct and l_correct:
            both_right += 1
        else:
            both_wrong += 1

        # Only learning scorer updates
        learning.update(f, category_index=cat_idx,
                        action_index=r_l.action_index,
                        correct=l_correct)

        # Checkpoint
        if (i + 1) % checkpoint_every == 0 or i == len(stream) - 1:
            ev_f = evaluate_panel(frozen, test, categories, actions, factor_key, factor_names)
            ev_l = evaluate_panel(learning, test, categories, actions, factor_key, factor_names)
            checkpoints.append({
                "decisions": i + 1,
                "frozen_acc": ev_f["accuracy"],
                "learning_acc": ev_l["accuracy"],
                "frozen_esc_sens": ev_f["escalation_sensitivity"],
                "learning_esc_sens": ev_l["escalation_sensitivity"],
            })

    # Final panel
    final_f = evaluate_panel(frozen, test, categories, actions, factor_key, factor_names)
    final_l = evaluate_panel(learning, test, categories, actions, factor_key, factor_names)

    return {
        "seed": seed,
        "warmup": warmup_n,
        "stream": len(stream),
        "panel": len(test),
        "frozen_final": final_f,
        "learning_final": final_l,
        "corrections": corrections,
        "degradations": degradations,
        "both_right": both_right,
        "both_wrong": both_wrong,
        "checkpoints": checkpoints,
    }


def main():
    seeds = list(range(5))
    penalty_ratio = 3.5
    n_prototypes = 5
    t0 = time.time()

    # ── NHAMCS ──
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
    print(f"EXP-N3: GLVQ Frozen vs Learning on NHAMCS")
    print(f"{len(data)} cases, {n_prototypes} prototypes/action, penalty {penalty_ratio}:1")
    print(f"Actions: {actions}")
    print("=" * 70)

    results = []
    for seed in seeds:
        r = run_one_seed(data, categories, actions, n_factors, fkey,
                         factor_names, seed, penalty_ratio, n_prototypes)
        results.append(r)

        f_acc = r["frozen_final"]["accuracy"] * 100
        l_acc = r["learning_final"]["accuracy"] * 100
        f_esc = (r["frozen_final"]["escalation_sensitivity"] or 0) * 100
        l_esc = (r["learning_final"]["escalation_sensitivity"] or 0) * 100
        delta = l_acc - f_acc
        print(f"  Seed {seed}: frozen={f_acc:.1f}% learning={l_acc:.1f}% "
              f"delta={delta:+.1f}pp  esc: {f_esc:.0f}%→{l_esc:.0f}%  "
              f"corr={r['corrections']} degr={r['degradations']}")

    # Summary
    f_accs = [r["frozen_final"]["accuracy"] for r in results]
    l_accs = [r["learning_final"]["accuracy"] for r in results]
    f_escs = [r["frozen_final"]["escalation_sensitivity"] or 0 for r in results]
    l_escs = [r["learning_final"]["escalation_sensitivity"] or 0 for r in results]
    corrs = [r["corrections"] for r in results]
    degrs = [r["degradations"] for r in results]

    print(f"\n  SUMMARY (GLVQ, {penalty_ratio}:1, {n_prototypes} prototypes):")
    print(f"    Frozen accuracy:    {np.mean(f_accs)*100:.1f}% ± {np.std(f_accs)*100:.1f}%")
    print(f"    Learning accuracy:  {np.mean(l_accs)*100:.1f}% ± {np.std(l_accs)*100:.1f}%")
    print(f"    Delta:              {(np.mean(l_accs)-np.mean(f_accs))*100:+.1f} pp")
    print(f"    Frozen esc sens:    {np.mean(f_escs)*100:.1f}%")
    print(f"    Learning esc sens:  {np.mean(l_escs)*100:.1f}%")
    print(f"    Avg corrections:    {np.mean(corrs):.1f}")
    print(f"    Avg degradations:   {np.mean(degrs):.1f}")
    print(f"    Ratio:              {np.mean(corrs):.1f} : {np.mean(degrs):.1f}")

    # Checkpoint trajectory (seed 0)
    if results[0]["checkpoints"]:
        print(f"\n  Checkpoint trajectory (seed 0):")
        for cp in results[0]["checkpoints"]:
            d = cp["decisions"]
            fa = cp["frozen_acc"] * 100
            la = cp["learning_acc"] * 100
            fe = (cp["frozen_esc_sens"] or 0) * 100
            le = (cp["learning_esc_sens"] or 0) * 100
            print(f"    +{d:3d}: frozen={fa:.1f}% learning={la:.1f}% "
                  f"delta={la-fa:+.1f}pp  esc: {fe:.0f}%→{le:.0f}%")

    # Save
    output = {
        "experiment": "EXP-N3: GLVQ Frozen vs Learning (NHAMCS)",
        "penalty_ratio": penalty_ratio,
        "n_prototypes": n_prototypes,
        "results": [{k: v for k, v in r.items()} for r in results],
        "summary": {
            "frozen_mean": round(np.mean(f_accs), 4),
            "learning_mean": round(np.mean(l_accs), 4),
            "delta_pp": round((np.mean(l_accs) - np.mean(f_accs)) * 100, 1),
            "frozen_esc_sens": round(np.mean(f_escs), 4),
            "learning_esc_sens": round(np.mean(l_escs), 4),
        },
    }
    out_path = Path("exp_glvq_frozen_vs_learning_results.json")
    out_path.write_text(json.dumps(output, indent=2, default=str))

    elapsed = time.time() - t0
    print(f"\nSaved to {out_path} ({elapsed:.1f}s)")


if __name__ == "__main__":
    main()
