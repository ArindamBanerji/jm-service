#!/usr/bin/env python3
"""
NHAMCS Transform Search — Data-driven factor extraction for centroid classification.

Instead of guessing transformations, let the data tell us what projection
makes centroid classification work.

Approach:
  1. Data assessment: measure class overlap, centroid distances, separability
  2. Transform search: NCA, polynomial LDA, kernel PCA+LDA, autoencoder
  3. For each: compute centroid separation AND run ProfileScorer
  4. Report: which transform closes the gap to RF's 70%

No API calls. Runs in seconds.
"""

import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.decomposition import PCA, KernelPCA
from sklearn.neighbors import NeighborhoodComponentsAnalysis, NearestCentroid
from sklearn.preprocessing import StandardScaler, PolynomialFeatures
from sklearn.pipeline import Pipeline
from sklearn.metrics import silhouette_score
from sklearn.ensemble import RandomForestClassifier

from gae import build_profile_scorer

# ── Config ──
CATEGORIES = ["chest_pain", "respiratory", "neurological", "abdominal"]
ACTIONS = ["discharge", "monitor", "escalate"]

RAW_FEATURES = [
    "comorbidity_load", "time_since_onset", "age_normalized",
    "acuity_composite", "vitals_deviation", "num_providers",
    "num_medications", "vitals_stability", "lab_trend", "escalation_signal",
]


def wilson_ci(correct: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return 0.0, 0.0
    p = correct / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denom
    return max(0, center - spread), min(1, center + spread)


def load_data():
    sys.path.insert(0, ".")
    from nhamcs_sweep_v2 import parse_nhamcs_full
    return parse_nhamcs_full("nhamcs_data/ed2021")


def get_X_y(data, features=RAW_FEATURES):
    X = np.array([[s["factors_all"][f] for f in features] for s in data])
    y = np.array([s["physician_action"] for s in data])
    cats = np.array([CATEGORIES.index(s["category"]) for s in data])
    return X, y, cats


def stratified_split(data, seed=0, test_frac=0.3):
    rng = random.Random(seed)
    by_cat = {c: [] for c in CATEGORIES}
    for i, s in enumerate(data):
        by_cat[s["category"]].append(i)
    train_idx, test_idx = [], []
    for cat in CATEGORIES:
        items = by_cat[cat][:]
        rng.shuffle(items)
        n_test = round(len(items) * test_frac)
        test_idx.extend(items[:n_test])
        train_idx.extend(items[n_test:])
    return np.array(train_idx), np.array(test_idx)


def centroid_classify(X_train, y_train, X_test, y_test, actions=ACTIONS):
    """Nearest centroid classification with per-action centroids."""
    centroids = {}
    for a in actions:
        mask = y_train == a
        if mask.sum() > 0:
            centroids[a] = X_train[mask].mean(axis=0)
        else:
            centroids[a] = np.zeros(X_train.shape[1])

    correct = 0
    for i in range(len(X_test)):
        dists = {a: np.linalg.norm(X_test[i] - c) for a, c in centroids.items()}
        pred = min(dists, key=dists.get)
        if pred == y_test[i]:
            correct += 1
    return correct / len(y_test)


def profiler_classify(X_train, y_train, X_test, y_test, cats_train, cats_test):
    """Run through ProfileScorer."""
    n_fac = X_train.shape[1]

    # Normalize to [0,1]
    mins = X_train.min(axis=0)
    maxs = X_train.max(axis=0)
    ranges = maxs - mins
    ranges[ranges == 0] = 1.0
    X_train_n = (X_train - mins) / ranges
    X_test_n = np.clip((X_test - mins) / ranges, 0, 1)

    # Build centroids per (category, action)
    centroids = {}
    for cat in CATEGORIES:
        centroids[cat] = {}
        ci = CATEGORIES.index(cat)
        for act in ACTIONS:
            mask = (y_train == act) & (cats_train == ci)
            if mask.sum() >= 2:
                centroids[cat][act] = X_train_n[mask].mean(axis=0).tolist()
            else:
                global_mask = y_train == act
                if global_mask.sum() > 0:
                    centroids[cat][act] = X_train_n[global_mask].mean(axis=0).tolist()
                else:
                    centroids[cat][act] = [0.5] * n_fac

    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=n_fac)

    correct = 0
    for i in range(len(X_test)):
        result = scorer.score(X_test_n[i], category_index=int(cats_test[i]))
        if ACTIONS[result.action_index] == y_test[i]:
            correct += 1
    return correct / len(y_test)


# ── Part 1: Data Assessment ──

def assess_data(X, y):
    """Measure class overlap and separability."""
    print("\n" + "=" * 70)
    print("  PART 1: Data Assessment")
    print("=" * 70)

    scaler = StandardScaler()
    X_s = scaler.fit_transform(X)

    # 1. Inter-class centroid distances
    print("\n── Centroid Distances (standardized) ──")
    centroids = {a: X_s[y == a].mean(axis=0) for a in ACTIONS}
    for i, a1 in enumerate(ACTIONS):
        for a2 in ACTIONS[i+1:]:
            d = np.linalg.norm(centroids[a1] - centroids[a2])
            print(f"  {a1:>12} ↔ {a2:<12}: {d:.3f}")

    # 2. Within-class spread (mean distance to centroid)
    print("\n── Within-Class Spread ──")
    for a in ACTIONS:
        mask = y == a
        dists = np.linalg.norm(X_s[mask] - centroids[a], axis=1)
        print(f"  {a:>12}: mean={dists.mean():.3f}  std={dists.std():.3f}  n={mask.sum()}")

    # 3. Fisher ratio per feature
    print("\n── Fisher Ratio per Feature (between / within variance) ──")
    overall_mean = X_s.mean(axis=0)
    s_b = np.zeros(X_s.shape[1])
    s_w = np.zeros(X_s.shape[1])
    for a in ACTIONS:
        mask = y == a
        n_k = mask.sum()
        class_mean = X_s[mask].mean(axis=0)
        s_b += n_k * (class_mean - overall_mean) ** 2
        s_w += ((X_s[mask] - class_mean) ** 2).sum(axis=0)
    fisher = s_b / (s_w + 1e-10)
    for i, f in enumerate(RAW_FEATURES):
        bar = "█" * int(fisher[i] * 50)
        print(f"  {f:>22s}: {fisher[i]:.4f}  {bar}")

    # 4. Silhouette score
    sil = silhouette_score(X_s, y, sample_size=min(1000, len(y)))
    print(f"\n  Silhouette score: {sil:.3f} (>0.5 = well separated, <0.25 = overlapping)")

    # 5. Per-feature overlap: how many discharge patients fall within
    #    the escalate centroid's 1-sigma radius, and vice versa
    print("\n── Class Overlap (% of class A within 1σ of class B's centroid) ──")
    for a1 in ACTIONS:
        for a2 in ACTIONS:
            if a1 == a2:
                continue
            mask_a1 = y == a1
            c_a2 = centroids[a2]
            sigma_a2 = X_s[y == a2].std(axis=0).mean()
            dists = np.linalg.norm(X_s[mask_a1] - c_a2, axis=1)
            overlap = (dists < sigma_a2 * X_s.shape[1] ** 0.5).mean()
            print(f"  {a1:>12} in {a2}'s region: {overlap:.1%}")

    return fisher, sil


# ── Part 2: Transform Search ──

def search_transforms(data, n_seeds=5):
    """Try multiple transformations, measure centroid accuracy for each."""
    print("\n" + "=" * 70)
    print("  PART 2: Transform Search")
    print("=" * 70)

    X_all, y_all, cats_all = get_X_y(data)
    results = {}

    transforms = {
        "Raw (baseline)": "raw",
        "NCA → 6D": "nca_6",
        "NCA → 2D": "nca_2",
        "Poly(2) + LDA": "poly_lda",
        "Poly(2) + LDA (empirical)": "poly_lda_emp",
        "KernelPCA(rbf) + LDA": "kpca_lda",
        "RF-proximity embedding": "rf_prox",
        "Multi-centroid (ESI subdivide)": "multi_centroid",
    }

    for label, method in transforms.items():
        accs_centroid = []
        accs_profiler = []

        for seed in range(n_seeds):
            train_idx, test_idx = stratified_split(data, seed=seed)

            X_train, y_train = X_all[train_idx], y_all[train_idx]
            X_test, y_test = X_all[test_idx], y_all[test_idx]
            cats_train, cats_test = cats_all[train_idx], cats_all[test_idx]

            scaler = StandardScaler()
            X_train_s = scaler.fit_transform(X_train)
            X_test_s = scaler.transform(X_test)

            try:
                if method == "raw":
                    X_tr, X_te = X_train_s, X_test_s

                elif method == "nca_6":
                    nca = NeighborhoodComponentsAnalysis(
                        n_components=6, random_state=seed, max_iter=100
                    )
                    nca.fit(X_train_s, y_train)
                    X_tr = nca.transform(X_train_s)
                    X_te = nca.transform(X_test_s)

                elif method == "nca_2":
                    nca = NeighborhoodComponentsAnalysis(
                        n_components=2, random_state=seed, max_iter=100
                    )
                    nca.fit(X_train_s, y_train)
                    X_tr = nca.transform(X_train_s)
                    X_te = nca.transform(X_test_s)

                elif method == "poly_lda":
                    poly = PolynomialFeatures(degree=2, interaction_only=False, include_bias=False)
                    X_train_p = poly.fit_transform(X_train_s)
                    X_test_p = poly.transform(X_test_s)
                    lda = LinearDiscriminantAnalysis(solver='eigen', shrinkage='auto',
                                                     priors=[1/3, 1/3, 1/3])
                    lda.fit(X_train_p, y_train)
                    X_tr = lda.transform(X_train_p)
                    X_te = lda.transform(X_test_p)

                elif method == "poly_lda_emp":
                    poly = PolynomialFeatures(degree=2, interaction_only=False, include_bias=False)
                    X_train_p = poly.fit_transform(X_train_s)
                    X_test_p = poly.transform(X_test_s)
                    lda = LinearDiscriminantAnalysis(solver='eigen', shrinkage='auto')
                    lda.fit(X_train_p, y_train)
                    X_tr = lda.transform(X_train_p)
                    X_te = lda.transform(X_test_p)

                elif method == "kpca_lda":
                    kpca = KernelPCA(n_components=20, kernel='rbf', gamma=0.1,
                                     random_state=seed)
                    X_train_k = kpca.fit_transform(X_train_s)
                    X_test_k = kpca.transform(X_test_s)
                    lda = LinearDiscriminantAnalysis(solver='eigen', shrinkage='auto',
                                                     priors=[1/3, 1/3, 1/3])
                    lda.fit(X_train_k, y_train)
                    X_tr = lda.transform(X_train_k)
                    X_te = lda.transform(X_test_k)

                elif method == "rf_prox":
                    # Train RF, extract leaf co-occurrence as embedding
                    rf = RandomForestClassifier(100, random_state=seed, class_weight="balanced")
                    rf.fit(X_train_s, y_train)
                    # Use RF's apply() as features (leaf node IDs → one-hot → PCA)
                    leaves_train = rf.apply(X_train_s)  # N × 100 trees
                    leaves_test = rf.apply(X_test_s)
                    # PCA on leaf assignments
                    pca = PCA(n_components=6)
                    X_tr = pca.fit_transform(leaves_train.astype(float))
                    X_te = pca.transform(leaves_test.astype(float))

                elif method == "multi_centroid":
                    # Subdivide by ESI level within each category
                    # Create fine-grained labels: category_esi_action
                    esi_data = []
                    for s in data:
                        esi = s.get("esi_level")
                        esi_bin = "low" if esi and esi >= 4 else "mid" if esi == 3 else "high"
                        esi_data.append(esi_bin)

                    # Compute sub-centroids per (category, esi_bin, action)
                    X_tr, X_te = X_train_s, X_test_s
                    # For multi-centroid, we score differently
                    sub_centroids = {}
                    for ci, cat in enumerate(CATEGORIES):
                        cat_mask = cats_train == ci
                        for esi_bin in ["low", "mid", "high"]:
                            esi_mask = np.array([esi_data[idx] == esi_bin for idx in train_idx])
                            for act in ACTIONS:
                                act_mask = y_train == act
                                combined = cat_mask & esi_mask & act_mask
                                if combined.sum() >= 2:
                                    key = (cat, esi_bin, act)
                                    sub_centroids[key] = X_train_s[combined].mean(axis=0)

                    # Classify: find nearest sub-centroid, return its action
                    correct_mc = 0
                    for i in range(len(X_test)):
                        ci = int(cats_test[i])
                        cat = CATEGORIES[ci]
                        esi_bin = esi_data[test_idx[i]]
                        # First try same (cat, esi_bin), then fall back to any esi_bin
                        best_dist = float('inf')
                        best_act = "discharge"
                        for act in ACTIONS:
                            for eb in [esi_bin, "low", "mid", "high"]:
                                key = (cat, eb, act)
                                if key in sub_centroids:
                                    d = np.linalg.norm(X_test_s[i] - sub_centroids[key])
                                    if d < best_dist:
                                        best_dist = d
                                        best_act = act
                                    break  # use first match (prefer same esi_bin)

                        if best_act == y_test[i]:
                            correct_mc += 1

                    accs_centroid.append(correct_mc / len(X_test))
                    accs_profiler.append(correct_mc / len(X_test))  # same for multi-centroid
                    continue  # skip normal centroid/profiler

                else:
                    continue

                # Centroid classification in transformed space
                acc_c = centroid_classify(X_tr, y_train, X_te, y_test)
                accs_centroid.append(acc_c)

                # ProfileScorer in transformed space (if dim <= 10)
                if X_tr.shape[1] <= 10:
                    acc_p = profiler_classify(X_tr, y_train, X_te, y_test,
                                              cats_train, cats_test)
                    accs_profiler.append(acc_p)
                else:
                    accs_profiler.append(acc_c)  # fallback

            except Exception as e:
                print(f"  {label}: ERROR — {e}")
                accs_centroid.append(0)
                accs_profiler.append(0)

        mean_c = np.mean(accs_centroid)
        std_c = np.std(accs_centroid)
        mean_p = np.mean(accs_profiler)

        results[label] = {
            "centroid_mean": float(mean_c), "centroid_std": float(std_c),
            "profiler_mean": float(mean_p),
        }
        marker = " ★" if mean_c > 0.6 else ""
        print(f"  {label:>35s}: centroid={mean_c:.1%} ± {std_c:.1%}  profiler={mean_p:.1%}{marker}")

    return results


# ── Part 3: Best transform deep dive ──

def deep_dive_best(data, method_name, n_seeds=5):
    """Confusion matrix and per-action metrics for the best transform."""
    print(f"\n── Deep Dive: {method_name} ──")

    X_all, y_all, cats_all = get_X_y(data)
    train_idx, test_idx = stratified_split(data, seed=0)
    X_train, y_train = X_all[train_idx], y_all[train_idx]
    X_test, y_test = X_all[test_idx], y_all[test_idx]

    scaler = StandardScaler()
    X_train_s = scaler.fit_transform(X_train)
    X_test_s = scaler.transform(X_test)

    # Determine best method and apply
    if "NCA" in method_name:
        n_comp = 6 if "6D" in method_name else 2
        nca = NeighborhoodComponentsAnalysis(n_components=n_comp, random_state=0, max_iter=100)
        nca.fit(X_train_s, y_train)
        X_tr = nca.transform(X_train_s)
        X_te = nca.transform(X_test_s)
    elif "rf_prox" in method_name.lower() or "RF" in method_name:
        rf = RandomForestClassifier(100, random_state=0, class_weight="balanced")
        rf.fit(X_train_s, y_train)
        leaves_train = rf.apply(X_train_s)
        leaves_test = rf.apply(X_test_s)
        pca = PCA(n_components=6)
        X_tr = pca.fit_transform(leaves_train.astype(float))
        X_te = pca.transform(leaves_test.astype(float))
    elif "Poly" in method_name:
        poly = PolynomialFeatures(degree=2, interaction_only=False, include_bias=False)
        X_train_p = poly.fit_transform(X_train_s)
        X_test_p = poly.transform(X_test_s)
        emp = "empirical" in method_name.lower()
        lda = LinearDiscriminantAnalysis(solver='eigen', shrinkage='auto',
                                         priors=None if emp else [1/3, 1/3, 1/3])
        lda.fit(X_train_p, y_train)
        X_tr = lda.transform(X_train_p)
        X_te = lda.transform(X_test_p)
    else:
        X_tr, X_te = X_train_s, X_test_s

    # Centroid classification
    centroids = {a: X_tr[y_train == a].mean(axis=0) for a in ACTIONS}
    confusion = {a: {b: 0 for b in ACTIONS} for a in ACTIONS}
    for i in range(len(X_te)):
        dists = {a: np.linalg.norm(X_te[i] - c) for a, c in centroids.items()}
        pred = min(dists, key=dists.get)
        confusion[y_test[i]][pred] += 1

    header = "".join(f"{a:>12}" for a in ACTIONS)
    print(f"{'':>20}{header}")
    for true_act in ACTIONS:
        row = ""
        for pred_act in ACTIONS:
            v = confusion[true_act][pred_act]
            marker = " ◀" if true_act == pred_act else "  "
            row += f"{v:>10}{marker}"
        print(f"{true_act:>20}{row}")

    for act in ACTIONS:
        tp = confusion[act][act]
        fn = sum(confusion[act][b] for b in ACTIONS) - tp
        fp = sum(confusion[a][act] for a in ACTIONS) - tp
        sens = tp / (tp + fn) if (tp + fn) > 0 else 0
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0
        print(f"  {act:>12}: sens={sens:.1%}  prec={prec:.1%}  n={tp+fn}")


if __name__ == "__main__":
    print("Loading NHAMCS data...")
    data = load_data()
    print(f"Loaded {len(data)} scenarios")

    X, y, _ = get_X_y(data)

    # Part 1: Assess
    fisher, sil = assess_data(X, y)

    # Part 2: Search transforms
    results = search_transforms(data, n_seeds=5)

    # Part 3: Deep dive on the best
    best_name = max(results, key=lambda k: results[k]["centroid_mean"])
    best_acc = results[best_name]["centroid_mean"]
    print(f"\n  Best transform: {best_name} at {best_acc:.1%}")

    if best_acc > 0.50:
        deep_dive_best(data, best_name)

    # Final summary
    print(f"\n{'=' * 70}")
    print(f"  FINAL SUMMARY")
    print(f"{'=' * 70}")
    print(f"  {'Method':>35s}  {'Accuracy':>10s}")
    print(f"  {'─' * 35}  {'─' * 10}")
    ref = {
        "GAE original (baseline)": 0.481,
        "Majority class": 0.744,
        "Random Forest": 0.698,
        "k-NN (k=5)": 0.741,
    }
    for name, acc in ref.items():
        print(f"  {name:>35s}  {acc:.1%}")
    print()
    for name, r in sorted(results.items(), key=lambda x: -x[1]["centroid_mean"]):
        marker = " ★" if r["centroid_mean"] > 0.6 else ""
        print(f"  {name:>35s}  {r['centroid_mean']:.1%}{marker}")

    with open("nhamcs_transform_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved to nhamcs_transform_results.json")
