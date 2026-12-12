#!/usr/bin/env python3
"""
NHAMCS Penalty Sweep — Find the sweet spot between
  GLVQ unweighted (9.6% esc sens) and 20:1 (100% esc sens, 0% discharge).

Sweep: escalate penalty from 1 to 20, monitor from 1 to 10.
Target: both discharge AND escalate sensitivity > 50%.

No API calls. ~3 minutes.
"""

import json
import math
import random
import sys
from collections import Counter

import numpy as np
from sklearn.preprocessing import StandardScaler

CATEGORIES = ["chest_pain", "respiratory", "neurological", "abdominal"]
ACTIONS = ["discharge", "monitor", "escalate"]

RAW_FEATURES = [
    "comorbidity_load", "time_since_onset", "age_normalized",
    "acuity_composite", "vitals_deviation", "num_providers",
    "num_medications", "vitals_stability", "lab_trend", "escalation_signal",
]

N_SEEDS = 3  # faster sweep


def load_data():
    sys.path.insert(0, ".")
    from nhamcs_sweep_v2 import parse_nhamcs_full
    return parse_nhamcs_full("nhamcs_data/ed2021")


def get_X_y(data):
    X = np.array([[s["factors_all"][f] for f in RAW_FEATURES] for s in data])
    y = np.array([s["physician_action"] for s in data])
    cats = np.array([CATEGORIES.index(s["category"]) for s in data])
    return X, y, cats


def stratified_split(data, seed=0):
    rng = random.Random(seed)
    by_cat = {c: [] for c in CATEGORIES}
    for i, s in enumerate(data):
        by_cat[s["category"]].append(i)
    train_idx, test_idx = [], []
    for cat in CATEGORIES:
        items = by_cat[cat][:]
        rng.shuffle(items)
        n_test = round(len(items) * 0.3)
        test_idx.extend(items[:n_test])
        train_idx.extend(items[n_test:])
    return np.array(train_idx), np.array(test_idx)


def glvq_train(X_train, y_train, penalties, n_proto=5, lr=0.01, epochs=120, seed=0):
    rng = np.random.RandomState(seed)
    prototypes = {}
    for a in ACTIONS:
        cls = X_train[y_train == a]
        if len(cls) < n_proto:
            idx = rng.choice(len(cls), n_proto, replace=True)
        else:
            idx = rng.choice(len(cls), n_proto, replace=False)
        prototypes[a] = cls[idx].copy()

    cur_lr = lr
    for epoch in range(epochs):
        order = rng.permutation(len(X_train))
        for i in order:
            x = X_train[i]
            true_a = y_train[i]
            weight = penalties[true_a]

            d_plus, p_plus = float('inf'), (true_a, 0)
            d_minus, p_minus = float('inf'), (ACTIONS[0], 0)

            for a in ACTIONS:
                for j in range(len(prototypes[a])):
                    d = np.linalg.norm(x - prototypes[a][j])
                    if a == true_a and d < d_plus:
                        d_plus = d
                        p_plus = (a, j)
                    elif a != true_a and d < d_minus:
                        d_minus = d
                        p_minus = (a, j)

            denom = (d_plus + d_minus + 1e-10) ** 2
            mu = (d_plus - d_minus) / (d_plus + d_minus + 1e-10)
            sig_d = max(0.01, 1 - mu * mu)

            a_p, j_p = p_plus
            a_m, j_m = p_minus
            step = cur_lr * sig_d * weight

            prototypes[a_p][j_p] += step * (x - prototypes[a_p][j_p]) * d_minus / denom
            prototypes[a_m][j_m] -= step * (x - prototypes[a_m][j_m]) * d_plus / denom

        cur_lr *= 0.995

    return prototypes


def classify(X, prototypes):
    preds = []
    for i in range(len(X)):
        best_d, best_a = float('inf'), ACTIONS[0]
        for a in ACTIONS:
            for j in range(len(prototypes[a])):
                d = np.linalg.norm(X[i] - prototypes[a][j])
                if d < best_d:
                    best_d = d
                    best_a = a
        preds.append(best_a)
    return preds


def evaluate(y_true, y_pred):
    correct = sum(p == t for p, t in zip(y_true, y_pred))
    acc = correct / len(y_true)
    sens = {}
    for act in ACTIONS:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == act and p == act)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == act and p != act)
        sens[act] = tp / (tp + fn) if (tp + fn) > 0 else 0
    return acc, sens


if __name__ == "__main__":
    print("Loading NHAMCS data...")
    data = load_data()
    X_all, y_all, cats_all = get_X_y(data)
    print(f"Loaded {len(data)} scenarios")

    # Sweep: escalate penalty from 1 to 20, monitor penalty = escalate/2
    esc_penalties = [1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0, 7.0, 8.0, 10.0, 12.0, 15.0, 20.0]

    print(f"\n{'=' * 95}")
    print(f"  GLVQ Penalty Sweep — escalate penalty 1→20, discharge=1, monitor=penalty/2")
    print(f"  Target: discharge sens > 50% AND escalate sens > 50% (★★)")
    print(f"{'=' * 95}")
    print(f"  {'Esc Pen':>7s}  {'Mon Pen':>7s}  {'Accuracy':>8s}  {'Dis Sens':>8s}  {'Mon Sens':>8s}  {'Esc Sens':>8s}  {'Clinical':>8s}")
    print(f"  {'─'*7}  {'─'*7}  {'─'*8}  {'─'*8}  {'─'*8}  {'─'*8}  {'─'*8}")

    results = []
    best_balanced = None
    best_balanced_score = -1

    for esc_pen in esc_penalties:
        mon_pen = max(1.0, esc_pen / 2)
        penalties = {"discharge": 1.0, "monitor": mon_pen, "escalate": esc_pen}

        all_acc = []
        all_sens = {a: [] for a in ACTIONS}

        for seed in range(N_SEEDS):
            train_idx, test_idx = stratified_split(data, seed=seed)
            scaler = StandardScaler()
            X_train = scaler.fit_transform(X_all[train_idx])
            X_test = scaler.transform(X_all[test_idx])
            y_train, y_test = y_all[train_idx], y_all[test_idx]

            prototypes = glvq_train(X_train, y_train, penalties, n_proto=5,
                                     lr=0.01, epochs=120, seed=seed)
            preds = classify(X_test, prototypes)
            acc, sens = evaluate(y_test, preds)
            all_acc.append(acc)
            for a in ACTIONS:
                all_sens[a].append(sens[a])

        mean_acc = np.mean(all_acc)
        mean_sens = {a: np.mean(all_sens[a]) for a in ACTIONS}

        # Clinical score: weighted sensitivity
        clin = (1.0 * mean_sens["discharge"] + mon_pen * mean_sens["monitor"] +
                esc_pen * mean_sens["escalate"]) / (1.0 + mon_pen + esc_pen)

        # Balanced score: geometric mean of discharge and escalate sensitivity
        balanced = math.sqrt(mean_sens["discharge"] * mean_sens["escalate"]) if (
            mean_sens["discharge"] > 0 and mean_sens["escalate"] > 0) else 0

        marker = ""
        if mean_sens["discharge"] > 0.5 and mean_sens["escalate"] > 0.5:
            marker = " ★★"
        elif mean_sens["escalate"] > 0.5:
            marker = " ★"

        print(f"  {esc_pen:>7.1f}  {mon_pen:>7.1f}  {mean_acc:>7.1%}  {mean_sens['discharge']:>7.1%}  "
              f"{mean_sens['monitor']:>7.1%}  {mean_sens['escalate']:>7.1%}  {clin:>7.3f}{marker}")

        row = {
            "esc_penalty": esc_pen, "mon_penalty": mon_pen,
            "accuracy": float(mean_acc),
            "discharge_sens": float(mean_sens["discharge"]),
            "monitor_sens": float(mean_sens["monitor"]),
            "escalate_sens": float(mean_sens["escalate"]),
            "clinical_score": float(clin),
            "balanced_score": float(balanced),
        }
        results.append(row)

        if balanced > best_balanced_score:
            best_balanced_score = balanced
            best_balanced = row

    # Find the ★★ range
    star2 = [r for r in results if r["discharge_sens"] > 0.5 and r["escalate_sens"] > 0.5]

    print(f"\n{'=' * 95}")
    print(f"  SWEET SPOT")
    print(f"{'=' * 95}")

    if star2:
        best_star2 = max(star2, key=lambda r: r["balanced_score"])
        print(f"  Best ★★ (both >50%): escalate penalty = {best_star2['esc_penalty']}")
        print(f"    Accuracy:       {best_star2['accuracy']:.1%}")
        print(f"    Discharge sens: {best_star2['discharge_sens']:.1%}")
        print(f"    Escalate sens:  {best_star2['escalate_sens']:.1%}")
        print(f"    Monitor sens:   {best_star2['monitor_sens']:.1%}")
        print(f"    Clinical score: {best_star2['clinical_score']:.3f}")
        print(f"    Balanced score: {best_star2['balanced_score']:.3f}")
    else:
        print(f"  No penalty achieved both >50%. Best balanced:")
        print(f"    Penalty: {best_balanced['esc_penalty']}")
        print(f"    Accuracy: {best_balanced['accuracy']:.1%}")
        print(f"    Discharge: {best_balanced['discharge_sens']:.1%}")
        print(f"    Escalate: {best_balanced['escalate_sens']:.1%}")
        print(f"    Balanced: {best_balanced['balanced_score']:.3f}")

    # Compare with baselines
    print(f"\n── Comparison with baselines ──")
    print(f"  {'Method':>25s}  {'Accuracy':>8s}  {'Esc Sens':>8s}  {'Dis Sens':>8s}  {'Balanced':>8s}")
    print(f"  {'─'*25}  {'─'*8}  {'─'*8}  {'─'*8}  {'─'*8}")
    baselines = [
        ("Majority class", 0.744, 0.0, 1.0),
        ("RF (balanced)", 0.693, 0.544, 0.768),
        ("k-NN (k=5)", 0.735, 0.289, 0.903),
        ("GAE original", 0.487, 0.651, 0.447),
    ]
    for name, acc, esc, dis in baselines:
        bal = math.sqrt(dis * esc) if dis > 0 and esc > 0 else 0
        print(f"  {name:>25s}  {acc:>7.1%}  {esc:>7.1%}  {dis:>7.1%}  {bal:>7.3f}")

    if best_balanced:
        bal = best_balanced["balanced_score"]
        print(f"  {'GLVQ best balanced':>25s}  {best_balanced['accuracy']:>7.1%}  "
              f"{best_balanced['escalate_sens']:>7.1%}  {best_balanced['discharge_sens']:>7.1%}  {bal:>7.3f}")

    with open("nhamcs_penalty_sweep_results.json", "w") as f:
        json.dump({"sweep": results, "best_balanced": best_balanced,
                   "star2_range": star2}, f, indent=2)
    print(f"\n  Saved to nhamcs_penalty_sweep_results.json")
