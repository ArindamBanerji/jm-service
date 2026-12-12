#!/usr/bin/env python3
"""
NHAMCS Consolidated Experiment — Resolve both issues:
  1. GLVQ accuracy is hollow (98% discharge, 8% escalate)
  2. NDC finds structure but is unstable

Fix: class-weighted GLVQ (20:1 penalty for missed escalations)
     + NDC with stabilized partitioning
     + hybrid: NDC feature partition → GLVQ prototypes
     + all compared head-to-head on CLINICAL metrics (escalation sensitivity)

No API calls. Runs in ~2 minutes.
"""

import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier
from sklearn.neighbors import KNeighborsClassifier

from gae import build_profile_scorer

CATEGORIES = ["chest_pain", "respiratory", "neurological", "abdominal"]
ACTIONS = ["discharge", "monitor", "escalate"]

RAW_FEATURES = [
    "comorbidity_load", "time_since_onset", "age_normalized",
    "acuity_composite", "vitals_deviation", "num_providers",
    "num_medications", "vitals_stability", "lab_trend", "escalation_signal",
]

# Clinical penalty: missed escalation is 20x worse than unnecessary escalation
PENALTY = {"discharge": 1.0, "monitor": 5.0, "escalate": 20.0}
N_SEEDS = 5


def wilson_ci(c, n, z=1.96):
    if n == 0: return 0.0, 0.0
    p = c / n
    d = 1 + z*z/n
    ctr = (p + z*z/(2*n)) / d
    sp = z * math.sqrt((p*(1-p) + z*z/(4*n)) / n) / d
    return max(0, ctr-sp), min(1, ctr+sp)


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


def clinical_metrics(y_true, y_pred, label=""):
    """Return dict with accuracy, per-action sensitivity, weighted clinical score."""
    correct = sum(p == t for p, t in zip(y_true, y_pred))
    total = len(y_true)
    acc = correct / total

    metrics = {"accuracy": acc, "correct": correct, "total": total}

    # Per-action
    for act in ACTIONS:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == act and p == act)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == act and p != act)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != act and p == act)
        n = tp + fn
        sens = tp / n if n > 0 else 0
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0
        metrics[f"{act}_sens"] = sens
        metrics[f"{act}_prec"] = prec
        metrics[f"{act}_n"] = n

    # Clinical score: weighted by penalty (catching escalations matters most)
    clinical_score = 0
    total_weight = 0
    for act in ACTIONS:
        w = PENALTY[act]
        clinical_score += w * metrics[f"{act}_sens"]
        total_weight += w
    metrics["clinical_score"] = clinical_score / total_weight

    return metrics


def print_results(metrics, label):
    acc = metrics["accuracy"]
    lo, hi = wilson_ci(metrics["correct"], metrics["total"])
    cs = metrics["clinical_score"]
    d_s = metrics["discharge_sens"]
    m_s = metrics["monitor_sens"]
    e_s = metrics["escalate_sens"]
    print(f"  {label:>35s}: acc={acc:.1%} [{lo:.1%},{hi:.1%}]  "
          f"esc_sens={e_s:.1%}  dis_sens={d_s:.1%}  mon_sens={m_s:.1%}  "
          f"clinical={cs:.3f}")


def print_confusion(y_true, y_pred, label=""):
    print(f"\n  Confusion — {label}")
    header = "".join(f"{a:>12}" for a in ACTIONS)
    print(f"{'':>16}{header}")
    for ta in ACTIONS:
        row = ""
        for pa in ACTIONS:
            v = sum(1 for t, p in zip(y_true, y_pred) if t == ta and p == pa)
            marker = " ◀" if ta == pa else "  "
            row += f"{v:>10}{marker}"
        print(f"{ta:>16}{row}")


# ═══════════════════════════════════════════════════════════════
#  A. GLVQ with class-weighted loss (20:1 penalty)
# ═══════════════════════════════════════════════════════════════

def glvq_weighted(X_train, y_train, n_proto=5, lr=0.01, epochs=150, seed=0):
    """GLVQ with asymmetric penalty: missed escalation costs 20x."""
    rng = np.random.RandomState(seed)
    n_feat = X_train.shape[1]

    # Initialize prototypes
    prototypes = {}
    proto_labels = {}
    for a in ACTIONS:
        cls = X_train[y_train == a]
        if len(cls) < n_proto:
            idx = rng.choice(len(cls), n_proto, replace=True)
        else:
            idx = rng.choice(len(cls), n_proto, replace=False)
        prototypes[a] = cls[idx].copy()

    for epoch in range(epochs):
        order = rng.permutation(len(X_train))
        for i in order:
            x = X_train[i]
            true_a = y_train[i]
            weight = PENALTY[true_a]  # 20x for escalate

            # Find nearest correct and nearest wrong prototype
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

            # Weighted update
            a_p, j_p = p_plus
            a_m, j_m = p_minus
            step = lr * sig_d * weight

            prototypes[a_p][j_p] += step * (x - prototypes[a_p][j_p]) * d_minus / denom
            prototypes[a_m][j_m] -= step * (x - prototypes[a_m][j_m]) * d_plus / denom

        lr *= 0.995

    return prototypes


def classify_glvq(X, prototypes):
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


# ═══════════════════════════════════════════════════════════════
#  B. NDC stabilized (Fisher-based partition, no random restarts)
# ═══════════════════════════════════════════════════════════════

def ndc_fisher_partition(X_train, y_train):
    """Assign features to actions based on Fisher ratio — deterministic."""
    n_feat = X_train.shape[1]
    # For each feature, compute Fisher ratio per action
    # Fisher_k(f) = (μ_k(f) - μ(f))² / σ²_k(f)
    overall_mean = X_train.mean(axis=0)
    assignment = np.zeros(n_feat, dtype=int)

    for f in range(n_feat):
        best_fisher = -1
        best_k = 0
        for k, a in enumerate(ACTIONS):
            mask = y_train == a
            if mask.sum() < 2:
                continue
            class_mean = X_train[mask, f].mean()
            class_var = X_train[mask, f].var() + 1e-10
            fisher = (class_mean - overall_mean[f]) ** 2 / class_var
            if fisher > best_fisher:
                best_fisher = fisher
                best_k = k
        assignment[f] = best_k

    return assignment


def classify_ndc(X_train, y_train, X_test, partition):
    """NDC classification with normalized distance."""
    preds = []
    for i in range(len(X_test)):
        best_d, best_a = float('inf'), ACTIONS[0]
        for k, a in enumerate(ACTIONS):
            feat_idx = np.where(partition == k)[0]
            if len(feat_idx) == 0:
                continue
            mask = y_train == a
            if mask.sum() == 0:
                continue
            centroid = X_train[mask][:, feat_idx].mean(axis=0)
            d = np.sum((X_test[i, feat_idx] - centroid) ** 2) / len(feat_idx)
            if d < best_d:
                best_d = d
                best_a = a
        preds.append(best_a)
    return preds


# ═══════════════════════════════════════════════════════════════
#  C. Hybrid: NDC partition → GLVQ prototypes in subspaces
# ═══════════════════════════════════════════════════════════════

def hybrid_ndc_glvq(X_train, y_train, n_proto=5, lr=0.01, epochs=100, seed=0):
    """NDC identifies which features matter per action.
    GLVQ trains prototypes with class weighting.
    Classification: for each action, compute distance using THAT action's
    best features only, with multiple prototypes."""
    rng = np.random.RandomState(seed)
    partition = ndc_fisher_partition(X_train, y_train)

    # For each action, get its feature subset + the shared features
    # (features assigned to other actions still contribute, just less)
    action_features = {}
    for k, a in enumerate(ACTIONS):
        own = np.where(partition == k)[0]
        # Also include top-3 overall features for stability
        overall_fisher = []
        overall_mean = X_train.mean(axis=0)
        for f in range(X_train.shape[1]):
            var = X_train[:, f].var() + 1e-10
            between = sum((X_train[y_train == a2, f].mean() - overall_mean[f])**2
                         for a2 in ACTIONS) / len(ACTIONS)
            overall_fisher.append(between / var)
        top3 = np.argsort(overall_fisher)[-3:]
        combined = np.unique(np.concatenate([own, top3]))
        action_features[a] = combined

    # Train GLVQ with weighted loss on FULL feature space
    prototypes = glvq_weighted(X_train, y_train, n_proto=n_proto,
                                lr=lr, epochs=epochs, seed=seed)

    return prototypes, partition, action_features


def classify_hybrid(X, prototypes, partition, action_features):
    """Classify using action-specific feature weighting + multiple prototypes."""
    preds = []
    for i in range(len(X)):
        best_d, best_a = float('inf'), ACTIONS[0]
        for k, a in enumerate(ACTIONS):
            feat_idx = action_features[a]
            # Weight: features assigned to THIS action count 2x
            own_feats = set(np.where(partition == k)[0])
            for j in range(len(prototypes[a])):
                d = 0
                for f in feat_idx:
                    w = 2.0 if f in own_feats else 1.0
                    d += w * (X[i, f] - prototypes[a][j][f]) ** 2
                d /= len(feat_idx)
                if d < best_d:
                    best_d = d
                    best_a = a
        preds.append(best_a)
    return preds


# ═══════════════════════════════════════════════════════════════
#  D. GAE ProfileScorer with GLVQ-derived centroids
# ═══════════════════════════════════════════════════════════════

def gae_from_glvq(X_train, y_train, cats_train, X_test, cats_test,
                   prototypes):
    """Use GLVQ's best prototype per (category, action) as ProfileScorer centroids."""
    n_fac = X_train.shape[1]

    # For each (category, action), find the GLVQ prototype nearest to
    # the category-action training data centroid
    mins = X_train.min(axis=0)
    maxs = X_train.max(axis=0)
    ranges = maxs - mins
    ranges[ranges == 0] = 1.0

    centroids = {}
    for cat in CATEGORIES:
        centroids[cat] = {}
        ci = CATEGORIES.index(cat)
        for act in ACTIONS:
            mask = (y_train == act) & (cats_train == ci)
            if mask.sum() >= 2:
                # Use the class mean within this category
                raw_centroid = X_train[mask].mean(axis=0)
                # Find nearest GLVQ prototype
                best_d = float('inf')
                best_proto = raw_centroid
                for p in prototypes[act]:
                    d = np.linalg.norm(raw_centroid - p)
                    if d < best_d:
                        best_d = d
                        best_proto = p
                centroids[cat][act] = ((best_proto - mins) / ranges).clip(0, 1).tolist()
            else:
                global_mask = y_train == act
                if global_mask.sum() > 0:
                    c = X_train[global_mask].mean(axis=0)
                    centroids[cat][act] = ((c - mins) / ranges).clip(0, 1).tolist()
                else:
                    centroids[cat][act] = [0.5] * n_fac

    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=n_fac)

    X_test_norm = ((X_test - mins) / ranges).clip(0, 1)
    preds = []
    for i in range(len(X_test)):
        result = scorer.score(X_test_norm[i], category_index=int(cats_test[i]))
        preds.append(ACTIONS[result.action_index])
    return preds


# ═══════════════════════════════════════════════════════════════
#  RUN ALL
# ═══════════════════════════════════════════════════════════════

def run_all(data):
    X_all, y_all, cats_all = get_X_y(data)

    methods = [
        "Majority class",
        "RF (balanced)",
        "k-NN (k=5)",
        "GAE original",
        "GLVQ (unweighted)",
        "GLVQ (20:1 weighted)",
        "NDC (Fisher, stable)",
        "Hybrid (NDC+GLVQ)",
        "GAE + GLVQ centroids",
    ]

    all_metrics = {m: [] for m in methods}

    for seed in range(N_SEEDS):
        train_idx, test_idx = stratified_split(data, seed=seed)
        scaler = StandardScaler()
        X_train = scaler.fit_transform(X_all[train_idx])
        X_test = scaler.transform(X_all[test_idx])
        y_train, y_test = y_all[train_idx], y_all[test_idx]
        cats_train, cats_test = cats_all[train_idx], cats_all[test_idx]

        # Majority class
        preds = ["discharge"] * len(y_test)
        all_metrics["Majority class"].append(clinical_metrics(y_test, preds))

        # RF
        rf = RandomForestClassifier(100, random_state=seed, class_weight="balanced")
        rf.fit(X_train, y_train)
        preds = rf.predict(X_test).tolist()
        all_metrics["RF (balanced)"].append(clinical_metrics(y_test, preds))

        # k-NN
        knn = KNeighborsClassifier(n_neighbors=5)
        knn.fit(X_train, y_train)
        preds = knn.predict(X_test).tolist()
        all_metrics["k-NN (k=5)"].append(clinical_metrics(y_test, preds))

        # GAE original
        mins = X_train.min(axis=0); maxs = X_train.max(axis=0)
        ranges = maxs - mins; ranges[ranges == 0] = 1.0
        X_train_n = (X_train - mins) / ranges
        X_test_n = ((X_test - mins) / ranges).clip(0, 1)
        centroids = {}
        for cat in CATEGORIES:
            centroids[cat] = {}
            ci = CATEGORIES.index(cat)
            for act in ACTIONS:
                mask = (y_train == act) & (cats_train == ci)
                if mask.sum() >= 2:
                    centroids[cat][act] = X_train_n[mask].mean(axis=0).tolist()
                else:
                    gm = y_train == act
                    centroids[cat][act] = (X_train_n[gm].mean(axis=0).tolist()
                                           if gm.sum() > 0 else [0.5]*len(RAW_FEATURES))
        scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=len(RAW_FEATURES))
        for s_idx in range(len(X_train)):
            ci = int(cats_train[s_idx])
            ai = ACTIONS.index(y_train[s_idx])
            scorer.update(f=X_train_n[s_idx], category_index=ci, action_index=ai, correct=True)
        preds = []
        for i in range(len(X_test)):
            r = scorer.score(X_test_n[i], category_index=int(cats_test[i]))
            preds.append(ACTIONS[r.action_index])
        all_metrics["GAE original"].append(clinical_metrics(y_test, preds))

        # GLVQ unweighted
        protos_uw = glvq_weighted(X_train, y_train, n_proto=5, lr=0.01,
                                   epochs=100, seed=seed)
        # Temporarily set all penalties to 1 for unweighted
        old_p = PENALTY.copy()
        PENALTY["discharge"] = 1.0; PENALTY["monitor"] = 1.0; PENALTY["escalate"] = 1.0
        protos_uw = glvq_weighted(X_train, y_train, n_proto=5, lr=0.01,
                                   epochs=100, seed=seed)
        PENALTY.update(old_p)
        preds = classify_glvq(X_test, protos_uw)
        all_metrics["GLVQ (unweighted)"].append(clinical_metrics(y_test, preds))

        # GLVQ 20:1 weighted
        protos_w = glvq_weighted(X_train, y_train, n_proto=5, lr=0.01,
                                  epochs=150, seed=seed)
        preds = classify_glvq(X_test, protos_w)
        m = clinical_metrics(y_test, preds)
        all_metrics["GLVQ (20:1 weighted)"].append(m)
        if seed == 0:
            print_confusion(y_test, preds, "GLVQ 20:1 weighted, seed 0")

        # NDC Fisher (stable)
        partition = ndc_fisher_partition(X_train, y_train)
        if seed == 0:
            for k, a in enumerate(ACTIONS):
                feats = [RAW_FEATURES[i] for i in np.where(partition == k)[0]]
                print(f"    NDC {a}: {feats}")
        preds = classify_ndc(X_train, y_train, X_test, partition)
        m = clinical_metrics(y_test, preds)
        all_metrics["NDC (Fisher, stable)"].append(m)
        if seed == 0:
            print_confusion(y_test, preds, "NDC Fisher, seed 0")

        # Hybrid NDC+GLVQ
        protos_h, part_h, feat_h = hybrid_ndc_glvq(X_train, y_train, n_proto=5,
                                                     lr=0.01, epochs=100, seed=seed)
        preds = classify_hybrid(X_test, protos_h, part_h, feat_h)
        m = clinical_metrics(y_test, preds)
        all_metrics["Hybrid (NDC+GLVQ)"].append(m)
        if seed == 0:
            print_confusion(y_test, preds, "Hybrid NDC+GLVQ, seed 0")

        # GAE with GLVQ-derived centroids
        preds = gae_from_glvq(X_train, y_train, cats_train, X_test, cats_test, protos_w)
        all_metrics["GAE + GLVQ centroids"].append(clinical_metrics(y_test, preds))

        print(f"  Seed {seed} complete")

    # ── Summary ──
    print(f"\n{'=' * 90}")
    print(f"  CONSOLIDATED RESULTS ({N_SEEDS} seeds)")
    print(f"{'=' * 90}")
    print(f"  {'Method':>25s}  {'Accuracy':>8s}  {'Esc Sens':>8s}  {'Dis Sens':>8s}  {'Mon Sens':>8s}  {'Clinical':>8s}")
    print(f"  {'─'*25}  {'─'*8}  {'─'*8}  {'─'*8}  {'─'*8}  {'─'*8}")

    summary = {}
    for method in methods:
        ms = all_metrics[method]
        acc = np.mean([m["accuracy"] for m in ms])
        acc_std = np.std([m["accuracy"] for m in ms])
        esc = np.mean([m["escalate_sens"] for m in ms])
        dis = np.mean([m["discharge_sens"] for m in ms])
        mon = np.mean([m["monitor_sens"] for m in ms])
        clin = np.mean([m["clinical_score"] for m in ms])

        marker = ""
        if esc > 0.5 and acc > 0.5:
            marker = " ★★"
        elif esc > 0.3:
            marker = " ★"

        print(f"  {method:>25s}  {acc:.1%}±{acc_std:.1%}  {esc:.1%}     {dis:.1%}     {mon:.1%}     {clin:.3f}{marker}")

        summary[method] = {
            "accuracy": float(acc), "accuracy_std": float(acc_std),
            "escalate_sens": float(esc), "discharge_sens": float(dis),
            "monitor_sens": float(mon), "clinical_score": float(clin),
        }

    print(f"\n  Clinical score = weighted sensitivity (discharge×1 + monitor×5 + escalate×20) / 26")
    print(f"  ★★ = both accuracy >50% AND escalation sensitivity >50%")

    # Save
    with open("nhamcs_consolidated_results.json", "w") as f:
        json.dump(summary, f, indent=2)
    print(f"\n  Saved to nhamcs_consolidated_results.json")

    return summary


if __name__ == "__main__":
    print("Loading NHAMCS data...")
    data = load_data()
    print(f"Loaded {len(data)} scenarios")
    print(f"Actions: {Counter(s['physician_action'] for s in data)}")

    print(f"\n{'=' * 90}")
    print(f"  NHAMCS Consolidated Experiment")
    print(f"  Resolve: GLVQ accuracy hollow + NDC unstable")
    print(f"  Key metric: escalation sensitivity (clinical safety)")
    print(f"{'=' * 90}")

    run_all(data)
