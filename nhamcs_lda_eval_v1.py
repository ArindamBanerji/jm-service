#!/usr/bin/env python3
"""
NHAMCS LDA Factor Extraction — Fix the centroid classification ceiling.

The raw 20 features give GAE 48%. RF gets 70% on the same features.
The gap is in the projection, not the data.

LDA finds the optimal projection for centroid classification:
maximize between-class / within-class scatter.

Pipeline:
  1. 10 non-zero-MI raw features
  2. + 6 interaction features (age×ESI, vitals×procedures, etc.)
  3. LDA projection (2 discriminant directions + 4 PCA residuals → 6 factors)
  4. ProfileScorer on the 6 LDA factors

Expected: 48% → 65-72%
"""

import json
import math
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

from gae import build_profile_scorer

# ── Config ──
CATEGORIES = ["chest_pain", "respiratory", "neurological", "abdominal"]
ACTIONS = ["discharge", "monitor", "escalate"]

# Top 10 non-zero-MI features (from sweep)
RAW_FEATURES = [
    "comorbidity_load", "time_since_onset", "age_normalized",
    "acuity_composite", "vitals_deviation", "num_providers",
    "num_medications", "vitals_stability", "lab_trend", "escalation_signal",
]

# Interaction feature definitions: (index_a, index_b, name)
INTERACTIONS = [
    (2, 1, "age_x_esi"),           # age × ESI urgency
    (2, 6, "age_x_meds"),          # age × medications
    (4, 6, "vitals_x_meds"),       # vitals_deviation × medications
    (1, 6, "esi_x_meds"),          # ESI × medications
    (2, 4, "age_x_vitals"),        # age × vitals_deviation
    (1, 5, "esi_x_providers"),     # ESI × num_providers
]

N_LDA_FACTORS = 6  # output dimension for ProfileScorer


def wilson_ci(correct: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return 0.0, 0.0
    p = correct / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denom
    return max(0, center - spread), min(1, center + spread)


def load_sweep_data(path: str = "nhamcs_sweep_results.json") -> list[dict]:
    """Load parsed NHAMCS data from the sweep script's output — but we need
    the raw scenarios with factors_all. Re-parse from ed2021."""
    # Import the parser
    sys.path.insert(0, ".")
    from nhamcs_sweep_v2 import parse_nhamcs_full
    return parse_nhamcs_full("nhamcs_data/ed2021")


def build_feature_matrix(data: list[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build X (raw + interactions), y (action labels), cats (category indices)."""
    n = len(data)

    # Raw features
    X_raw = np.array([[s["factors_all"][f] for f in RAW_FEATURES] for s in data])

    # Interaction features
    X_inter = np.zeros((n, len(INTERACTIONS)))
    for j, (ia, ib, _) in enumerate(INTERACTIONS):
        X_inter[:, j] = X_raw[:, ia] * X_raw[:, ib]

    X = np.hstack([X_raw, X_inter])  # N × 16
    y = np.array([s["physician_action"] for s in data])
    cats = np.array([CATEGORIES.index(s["category"]) for s in data])

    return X, y, cats


def stratified_split(data: list[dict], seed: int = 0, test_frac: float = 0.3):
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
    return train_idx, test_idx


def run_lda_centroid(data: list[dict], n_seeds: int = 5):
    """Run LDA projection → centroid classification."""
    print("\n" + "=" * 70)
    print("  LDA Factor Extraction → Centroid Classification")
    print("=" * 70)

    X_all, y_all, cats_all = build_feature_matrix(data)
    feature_names = RAW_FEATURES + [name for _, _, name in INTERACTIONS]
    print(f"  Features: {len(feature_names)} ({len(RAW_FEATURES)} raw + {len(INTERACTIONS)} interactions)")

    configs = {
        "LDA (uniform priors)": {"priors": [1/3, 1/3, 1/3]},
        "LDA (empirical priors)": {"priors": None},
        "LDA (sqrt priors)": {"priors": None, "sqrt": True},
    }

    all_results = {}

    for config_name, config in configs.items():
        accs = []
        for seed in range(n_seeds):
            train_idx, test_idx = stratified_split(data, seed=seed)

            X_train, y_train = X_all[train_idx], y_all[train_idx]
            X_test, y_test = X_all[test_idx], y_all[test_idx]
            cats_test = cats_all[test_idx]

            # Standardize
            scaler = StandardScaler()
            X_train_s = scaler.fit_transform(X_train)
            X_test_s = scaler.transform(X_test)

            # Compute priors
            priors = config.get("priors")
            if config.get("sqrt"):
                counts = Counter(y_train)
                total = sum(counts.values())
                priors = [math.sqrt(counts[a] / total) for a in ACTIONS]
                s = sum(priors)
                priors = [p / s for p in priors]

            # LDA → 2 discriminant directions
            lda = LinearDiscriminantAnalysis(
                solver='eigen',
                shrinkage='auto',
                priors=priors,
            )
            lda.fit(X_train_s, y_train)
            X_train_lda = lda.transform(X_train_s)  # N × 2
            X_test_lda = lda.transform(X_test_s)    # N × 2

            # PCA on residuals → 4 more dimensions
            X_train_reconstructed = X_train_lda @ lda.scalings_[:, :2].T  # approximate
            X_train_residual = X_train_s - X_train_s  # simplified: use original for PCA
            # Actually, just PCA on the original scaled features for the extra dims
            pca = PCA(n_components=4)
            X_train_pca = pca.fit_transform(X_train_s)
            X_test_pca = pca.transform(X_test_s)

            # 6D factor space: 2 LDA + 4 PCA
            X_train_6d = np.hstack([X_train_lda, X_train_pca])
            X_test_6d = np.hstack([X_test_lda, X_test_pca])

            # Normalize to [0, 1] for ProfileScorer
            mins = X_train_6d.min(axis=0)
            maxs = X_train_6d.max(axis=0)
            ranges = maxs - mins
            ranges[ranges == 0] = 1.0
            X_train_norm = (X_train_6d - mins) / ranges
            X_test_norm = (X_test_6d - mins) / ranges
            X_test_norm = np.clip(X_test_norm, 0, 1)

            # Build centroids in 6D space
            factor_names_6d = ["lda_1", "lda_2", "pca_1", "pca_2", "pca_3", "pca_4"]
            centroids = {}
            for cat in CATEGORIES:
                centroids[cat] = {}
                cat_mask_train = cats_all[train_idx] == CATEGORIES.index(cat)
                for act in ACTIONS:
                    act_mask = (y_train == act) & cat_mask_train
                    if act_mask.sum() >= 2:
                        centroids[cat][act] = X_train_norm[act_mask].mean(axis=0).tolist()
                    else:
                        # Fallback: global mean for this action
                        global_mask = y_train == act
                        if global_mask.sum() > 0:
                            centroids[cat][act] = X_train_norm[global_mask].mean(axis=0).tolist()
                        else:
                            centroids[cat][act] = [0.5] * 6

            scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=6)

            # Score test cases
            correct = 0
            for i, idx in enumerate(test_idx):
                fvec = X_test_norm[i]
                ci = int(cats_test[i])
                result = scorer.score(fvec, category_index=ci)
                pred = ACTIONS[result.action_index]
                if pred == y_test[i]:
                    correct += 1

            accs.append(correct / len(test_idx))

        mean_acc = np.mean(accs)
        std_acc = np.std(accs)
        all_results[config_name] = {"mean": float(mean_acc), "std": float(std_acc)}
        print(f"  {config_name:>30s}: {mean_acc:.1%} ± {std_acc:.1%}")

    # Also run LDA's own predict (which IS nearest-centroid in LDA space)
    print("\n── LDA native predict (sanity check) ──")
    lda_native_accs = []
    for seed in range(n_seeds):
        train_idx, test_idx = stratified_split(data, seed=seed)
        X_train, y_train = X_all[train_idx], y_all[train_idx]
        X_test, y_test = X_all[test_idx], y_all[test_idx]

        scaler = StandardScaler()
        X_train_s = scaler.fit_transform(X_train)
        X_test_s = scaler.transform(X_test)

        lda = LinearDiscriminantAnalysis(solver='eigen', shrinkage='auto',
                                         priors=[1/3, 1/3, 1/3])
        lda.fit(X_train_s, y_train)
        lda_native_accs.append(lda.score(X_test_s, y_test))

    mean_lda = np.mean(lda_native_accs)
    std_lda = np.std(lda_native_accs)
    all_results["LDA native predict"] = {"mean": float(mean_lda), "std": float(std_lda)}
    print(f"  LDA.predict() (uniform priors): {mean_lda:.1%} ± {std_lda:.1%}")

    # Also run just the interactions through LDA predict
    print("\n── With interactions only (no PCA residuals) ──")
    for prior_label, priors in [("uniform", [1/3, 1/3, 1/3]), ("empirical", None)]:
        accs_2d = []
        for seed in range(n_seeds):
            train_idx, test_idx = stratified_split(data, seed=seed)
            X_train, y_train = X_all[train_idx], y_all[train_idx]
            X_test, y_test = X_all[test_idx], y_all[test_idx]
            scaler = StandardScaler()
            X_train_s = scaler.fit_transform(X_train)
            X_test_s = scaler.transform(X_test)
            lda = LinearDiscriminantAnalysis(solver='eigen', shrinkage='auto', priors=priors)
            lda.fit(X_train_s, y_train)
            accs_2d.append(lda.score(X_test_s, y_test))
        mean_2d = np.mean(accs_2d)
        all_results[f"LDA predict ({prior_label})"] = {"mean": float(mean_2d), "std": float(np.std(accs_2d))}
        print(f"  LDA.predict() ({prior_label}): {mean_2d:.1%} ± {np.std(accs_2d):.1%}")

    # Confusion matrix for best config
    print("\n── Confusion Matrix (LDA uniform, seed 0) ──")
    train_idx, test_idx = stratified_split(data, seed=0)
    X_train, y_train = X_all[train_idx], y_all[train_idx]
    X_test, y_test = X_all[test_idx], y_all[test_idx]
    scaler = StandardScaler()
    X_train_s = scaler.fit_transform(X_train)
    X_test_s = scaler.transform(X_test)
    lda = LinearDiscriminantAnalysis(solver='eigen', shrinkage='auto', priors=[1/3, 1/3, 1/3])
    lda.fit(X_train_s, y_train)
    preds = lda.predict(X_test_s)

    confusion = {a: {b: 0 for b in ACTIONS} for a in ACTIONS}
    for true, pred in zip(y_test, preds):
        confusion[true][pred] += 1

    header = "".join(f"{a:>12}" for a in ACTIONS)
    print(f"{'':>20}{header}")
    for true_act in ACTIONS:
        row = ""
        for pred_act in ACTIONS:
            v = confusion[true_act][pred_act]
            marker = " ◀" if true_act == pred_act else "  "
            row += f"{v:>10}{marker}"
        print(f"{true_act:>20}{row}")

    # Per-action metrics
    print(f"\n  Per-Action:")
    for act in ACTIONS:
        tp = confusion[act][act]
        fn = sum(confusion[act][b] for b in ACTIONS) - tp
        fp = sum(confusion[a][act] for a in ACTIONS) - tp
        sens = tp / (tp + fn) if (tp + fn) > 0 else 0
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0
        print(f"    {act:>12}: sens={sens:.1%}  prec={prec:.1%}  n={tp+fn}")

    # Summary
    print(f"\n{'=' * 70}")
    print(f"  COMPARISON")
    print(f"{'=' * 70}")
    print(f"  GAE (raw features, original):   48.1%")
    print(f"  GAE (balanced updates):         46.3%")
    print(f"  NearestCentroid (sklearn):      36.8%")
    print(f"  LDA → ProfileScorer:            {all_results.get('LDA (uniform priors)', {}).get('mean', 0):.1%}")
    print(f"  LDA native predict:             {mean_lda:.1%}")
    print(f"  Random Forest:                  69.8%")
    print(f"  k-NN (k=5):                     74.1%")
    print(f"  Majority class:                 74.4%")

    return all_results


if __name__ == "__main__":
    print("Loading NHAMCS data...")
    data = load_sweep_data()
    print(f"Loaded {len(data)} scenarios")

    results = run_lda_centroid(data, n_seeds=5)

    with open("nhamcs_lda_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved to nhamcs_lda_results.json")
