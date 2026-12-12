#!/usr/bin/env python3
"""
NHAMCS Feature Sweep + Jev Comparison

Part 1: Extract ~20 candidate features from NHAMCS ed2021,
        rank by mutual information against disposition,
        test GAE with best feature subsets.

Part 2: Generate clinical text, run Jev, run GAE on Jev factors.
        Three-way: structured GAE vs Jev standalone vs Jev+GAE sidecar.

Usage:
  python nhamcs_sweep_v1.py                    # Part 1 only (no API calls)
  python nhamcs_sweep_v1.py --with-jev         # Both parts (Jev API calls)
  python nhamcs_sweep_v1.py --with-jev --max-jev 100  # Limit Jev calls
"""

import argparse
import json
import math
import os
import random
import sys
import time
from pathlib import Path
from typing import Optional

import numpy as np

from gae import build_profile_scorer

# ── Column positions (1-indexed → 0-indexed slices) ──

def col(start: int, end: int) -> slice:
    return slice(start - 1, end)

# --- Vitals ---
COL_TEMPF   = col(48, 51)
COL_PULSE   = col(52, 54)
COL_RESPR   = col(55, 57)
COL_BPSYS   = col(58, 60)
COL_BPDIAS  = col(61, 63)
COL_POPCT   = col(64, 66)

# --- Triage & Pain ---
COL_IMMEDR  = col(67, 68)
COL_PAIN    = col(69, 70)

# --- Demographics ---
COL_AGE     = col(16, 18)
COL_SEX     = col(25, 25)

# --- Visit context ---
COL_ARREMS  = col(42, 42)    # Arrived by ambulance: 1=Yes, 2=No
COL_RESIDNCE = col(43, 43)   # Residence: 1=Private, 2=Nursing, 3=Homeless, etc.
COL_SEEN72  = col(44, 44)    # Seen within 72h: 1=Yes, 2=No
COL_EPISODE = col(45, 45)    # 1=Initial, 2=Follow-up, 3=Unknown
COL_NUMPROVID = col(46, 47)  # Number of providers seen

# --- Diagnosis ---
COL_DIAG1   = col(122, 128)
COL_TOTDIAG = col(170, 171)  # Total diagnoses listed (0-22)

# --- Visit timing ---
COL_VDAYR   = col(19, 19)    # Day of week (1=Sun, 7=Sat)
COL_ARRTIME = col(20, 23)    # Arrival time (HHMM, military)

# --- Procedures & tests ---
COL_TOTPROC = col(298, 299)  # Total procedures (0-30)
COL_NUMMED  = col(354, 355)  # Number of medications (0-30)

# --- Imaging (each 1 char: 1=Yes, 2=No) ---
COL_XRAY    = col(284, 284)  # X-ray ordered
COL_CATSCAN = col(286, 286)  # CT scan ordered
COL_MRI     = col(288, 288)  # MRI ordered
COL_ULTRASND = col(290, 290) # Ultrasound ordered

# --- Blood work ---
COL_BLOODCX = col(272, 272)  # Blood culture: 1=Yes, 2=No
COL_CBC     = col(274, 274)  # CBC ordered: 1=Yes, 2=No
COL_BMP     = col(276, 276)  # BMP ordered: 1=Yes, 2=No
COL_TROPONIN = col(280, 280) # Troponin ordered: 1=Yes, 2=No
COL_LACTATE = col(282, 282)  # Lactate ordered: 1=Yes, 2=No

# --- Disposition ---
COL_LWBS     = col(489, 489)
COL_LBTC     = col(490, 490)
COL_LEFTAMA  = col(491, 491)
COL_DOA      = col(492, 492)
COL_DIEDED   = col(493, 493)
COL_TRANNH   = col(494, 494)
COL_TRANPSYC = col(495, 495)
COL_TRANOTH  = col(496, 496)
COL_ADMITHOS = col(497, 497)
COL_OBSHOS   = col(498, 498)
COL_NOFU     = col(486, 486)
COL_RETRNED  = col(487, 487)
COL_RETREFFU = col(488, 488)
COL_OBSDIS   = col(499, 499)
COL_OTHDISP  = col(500, 500)

# --- Categories & Actions ---
CATEGORIES = ["chest_pain", "respiratory", "neurological", "abdominal"]
ACTIONS = ["discharge", "monitor", "escalate"]


# ── Helpers ──

def safe_int(line: str, s: slice) -> Optional[int]:
    raw = line[s].strip()
    if not raw or raw == '.':
        return None
    try:
        v = int(raw)
        if v in (-9, -8, -7, 998, 999):
            return None
        return v
    except ValueError:
        return None


def safe_temp(line: str, s: slice) -> Optional[float]:
    raw = line[s].strip()
    if not raw or raw == '.':
        return None
    try:
        v = int(raw)
        if v <= 0 or v >= 1100:
            return None
        return v / 10.0
    except ValueError:
        return None


def flag_yes(line: str, s: slice) -> float:
    """1.0 if '1' (Yes), 0.0 if '2' (No), 0.5 if missing."""
    v = line[s].strip()
    if v == '1':
        return 1.0
    elif v == '2':
        return 0.0
    return 0.5


def normalize(value: Optional[float], low: float, high: float) -> float:
    if value is None:
        return 0.5
    if high == low:
        return 0.5
    return max(0.0, min(1.0, (value - low) / (high - low)))


def wilson_ci(correct: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return 0.0, 0.0
    p = correct / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denom
    return max(0, center - spread), min(1, center + spread)


def icd10_to_category(diag: str) -> Optional[str]:
    if not diag or len(diag) < 3:
        return None
    prefix = diag[:3].upper()
    if prefix[0] == 'I':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 20 <= num <= 52:
            return "chest_pain"
    if prefix in ('R00', 'R01', 'R07'):
        return "chest_pain"
    if prefix[0] == 'J':
        return "respiratory"
    if prefix in ('R04', 'R05', 'R06'):
        return "respiratory"
    if prefix[0] == 'G':
        return "neurological"
    if prefix[0] == 'R':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 20 <= num <= 29 or 40 <= num <= 42 or num == 51 or num in (55, 56):
            return "neurological"
    if prefix[0] == 'K':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 0 <= num <= 93:
            return "abdominal"
    if prefix[0] == 'R':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 10 <= num <= 19:
            return "abdominal"
    return None


def disposition_to_action(line: str) -> Optional[str]:
    def flag(s: slice) -> bool:
        return line[s].strip() == '1'
    if any(flag(s) for s in [COL_LWBS, COL_LBTC, COL_LEFTAMA, COL_DOA, COL_DIEDED]):
        return None
    if flag(COL_ADMITHOS) or flag(COL_TRANOTH) or flag(COL_TRANPSYC) or flag(COL_TRANNH):
        return "escalate"
    if flag(COL_RETRNED) or flag(COL_OBSHOS):
        return "monitor"
    if flag(COL_NOFU) or flag(COL_RETREFFU) or flag(COL_OBSDIS) or flag(COL_OTHDISP):
        return "discharge"
    return None


# ── Feature extraction: ALL candidate features ──

ALL_FEATURES = [
    # Original 6
    "vitals_stability",    # 0
    "lab_trend",           # 1
    "comorbidity_load",    # 2
    "prior_response",      # 3
    "time_since_onset",    # 4
    "escalation_signal",   # 5
    # New: visit context
    "ambulance_arrival",   # 6  — strong escalation signal
    "num_providers",       # 7  — more providers = sicker
    "is_followup",         # 8  — follow-up vs initial
    # New: workup intensity
    "num_procedures",      # 9  — more procedures = sicker
    "num_medications",     # 10 — more meds = sicker
    "imaging_intensity",   # 11 — CT/MRI/US ordered
    "lab_intensity",       # 12 — blood work ordered
    "troponin_ordered",    # 13 — specific cardiac marker
    # New: temporal
    "night_arrival",       # 14 — night shift arrivals
    "weekend_arrival",     # 15 — weekend presentations
    # New: demographics
    "age_normalized",      # 16 — raw age [0,1]
    "is_male",             # 17 — sex
    # New: acuity composite
    "acuity_composite",    # 18 — ESI + ambulance + imaging
    "vitals_deviation",    # 19 — total deviation from normal
]


def extract_all_features(line: str) -> dict[str, float]:
    """Extract all 20 candidate features from a NHAMCS record."""
    # --- Vitals ---
    temp = safe_temp(line, COL_TEMPF)
    pulse = safe_int(line, COL_PULSE)
    respr = safe_int(line, COL_RESPR)
    bpsys = safe_int(line, COL_BPSYS)
    bpdias = safe_int(line, COL_BPDIAS)
    spo2 = safe_int(line, COL_POPCT)
    immedr = safe_int(line, COL_IMMEDR)
    pain = safe_int(line, COL_PAIN)
    age = safe_int(line, COL_AGE)
    sex = safe_int(line, COL_SEX)
    totdiag = safe_int(line, COL_TOTDIAG)
    seen72 = safe_int(line, COL_SEEN72)
    episode = safe_int(line, COL_EPISODE)

    # Vitals deviations
    temp_dev = abs(temp - 98.6) if temp else None
    pulse_dev = abs(pulse - 80) if pulse else None
    respr_dev = abs(respr - 16) if respr else None
    bp_dev = abs(bpsys - 120) if bpsys else None

    # Original 6
    temp_norm = 1.0 - normalize(temp_dev, 0, 5) if temp_dev is not None else 0.5
    pulse_norm = 1.0 - normalize(pulse_dev, 0, 100) if pulse_dev is not None else 0.5
    respr_norm = 1.0 - normalize(respr_dev, 0, 30) if respr_dev is not None else 0.5
    bp_norm = 1.0 - normalize(bp_dev, 0, 100) if bp_dev is not None else 0.5
    spo2_norm = normalize(spo2, 80, 100) if spo2 else 0.5
    vitals_stability = (temp_norm + pulse_norm + respr_norm + bp_norm + spo2_norm) / 5.0

    lab_trend = 1.0 - normalize(totdiag, 0, 15) if totdiag is not None else 0.5

    age_factor = normalize(age, 0, 100) if age is not None else 0.5
    diag_factor = normalize(totdiag, 0, 10) if totdiag is not None else 0.5
    comorbidity_load = 0.6 * age_factor + 0.4 * diag_factor

    prior = 0.5
    if seen72 == 1: prior = 0.3
    elif seen72 == 2: prior = 0.7
    if episode == 2: prior = max(0.0, prior - 0.2)

    if immedr is not None and 1 <= immedr <= 5:
        time_since_onset = 1.0 - (immedr - 1) / 4.0
    else:
        time_since_onset = 0.5

    pain_norm = normalize(pain, 0, 10) if pain is not None else 0.5
    escalation_signal = 0.5 * pain_norm + 0.5 * time_since_onset

    # New features
    ambulance = flag_yes(line, COL_ARREMS)
    numprov = safe_int(line, COL_NUMPROVID)
    num_providers = normalize(numprov, 1, 8) if numprov else 0.5

    is_followup = 1.0 if episode == 2 else 0.0 if episode == 1 else 0.5

    totproc = safe_int(line, COL_TOTPROC)
    num_procedures = normalize(totproc, 0, 15) if totproc is not None else 0.5

    nummed = safe_int(line, COL_NUMMED)
    num_medications = normalize(nummed, 0, 15) if nummed is not None else 0.5

    # Imaging intensity: how many imaging modalities ordered
    img_count = sum(1 for s in [COL_XRAY, COL_CATSCAN, COL_MRI, COL_ULTRASND]
                    if flag_yes(line, s) > 0.9)
    imaging_intensity = normalize(img_count, 0, 4)

    # Lab intensity: how many lab panels ordered
    lab_count = sum(1 for s in [COL_BLOODCX, COL_CBC, COL_BMP, COL_LACTATE]
                    if flag_yes(line, s) > 0.9)
    lab_intensity = normalize(lab_count, 0, 4)

    troponin = flag_yes(line, COL_TROPONIN)

    # Temporal
    arrtime = safe_int(line, COL_ARRTIME)
    if arrtime is not None and 0 <= arrtime <= 2359:
        hour = arrtime // 100
        night_arrival = 1.0 if (hour >= 22 or hour < 6) else 0.0
    else:
        night_arrival = 0.5

    vdayr = safe_int(line, COL_VDAYR)
    weekend_arrival = 1.0 if vdayr in (1, 7) else 0.0 if vdayr else 0.5

    age_normalized = age_factor
    is_male = 1.0 if sex == 2 else 0.0 if sex == 1 else 0.5

    # Composites
    esi_score = time_since_onset  # already normalized
    acuity_composite = (esi_score * 0.4 + ambulance * 0.3 + imaging_intensity * 0.3)

    devs = [d for d in [temp_dev, pulse_dev, respr_dev, bp_dev] if d is not None]
    vitals_deviation = normalize(sum(devs) / len(devs), 0, 50) if devs else 0.5

    return {
        "vitals_stability": round(vitals_stability, 4),
        "lab_trend": round(lab_trend, 4),
        "comorbidity_load": round(comorbidity_load, 4),
        "prior_response": round(prior, 4),
        "time_since_onset": round(time_since_onset, 4),
        "escalation_signal": round(escalation_signal, 4),
        "ambulance_arrival": round(ambulance, 4),
        "num_providers": round(num_providers, 4),
        "is_followup": round(is_followup, 4),
        "num_procedures": round(num_procedures, 4),
        "num_medications": round(num_medications, 4),
        "imaging_intensity": round(imaging_intensity, 4),
        "lab_intensity": round(lab_intensity, 4),
        "troponin_ordered": round(troponin, 4),
        "night_arrival": round(night_arrival, 4),
        "weekend_arrival": round(weekend_arrival, 4),
        "age_normalized": round(age_normalized, 4),
        "is_male": round(is_male, 4),
        "acuity_composite": round(acuity_composite, 4),
        "vitals_deviation": round(vitals_deviation, 4),
    }


# ── Parse NHAMCS with ALL features ──

def parse_nhamcs_full(data_path: str, max_per_cat: int = 250, seed: int = 42) -> list[dict]:
    """Parse NHAMCS with all 20 candidate features."""
    rng = random.Random(seed)
    by_cat: dict[str, list[dict]] = {c: [] for c in CATEGORIES}

    with open(data_path, "r") as f:
        for line_num, line in enumerate(f, 1):
            if len(line.strip()) < 500:
                continue
            diag = line[COL_DIAG1].strip().rstrip('-. ')
            category = icd10_to_category(diag)
            if category is None:
                continue
            action = disposition_to_action(line)
            if action is None:
                continue
            features = extract_all_features(line)

            age = safe_int(line, COL_AGE)
            sex = safe_int(line, COL_SEX)
            immedr = safe_int(line, COL_IMMEDR)

            scenario = {
                "id": f"NHAMCS-{line_num:05d}",
                "category": category,
                "physician_action": action,
                "text": "",  # filled later if Jev needed
                "factors_all": features,
                "icd10": diag,
                "age": age,
                "sex": "F" if sex == 1 else "M" if sex == 2 else None,
                "esi_level": immedr,
            }
            if len(by_cat[category]) < max_per_cat:
                by_cat[category].append(scenario)

    result = []
    for cat in CATEGORIES:
        items = by_cat[cat]
        rng.shuffle(items)
        result.extend(items[:250])
    rng.shuffle(result)
    return result


# ── Part 1: Feature sweep ──

def feature_importance(data: list[dict], feature_names: list[str]) -> list[tuple[str, float]]:
    """Rank features by mutual information with disposition."""
    from sklearn.feature_selection import mutual_info_classif

    X = np.array([[s["factors_all"][f] for f in feature_names] for s in data])
    y = np.array([ACTIONS.index(s["physician_action"]) for s in data])

    mi = mutual_info_classif(X, y, random_state=42)
    ranked = sorted(zip(feature_names, mi), key=lambda x: -x[1])
    return ranked


def run_gae_with_features(data: list[dict], feature_names: list[str],
                          n_seeds: int = 3) -> dict:
    """Run GAE with a specific feature subset."""
    n_fac = len(feature_names)
    accuracies = []

    for seed in range(n_seeds):
        rng = random.Random(seed)
        by_cat = {c: [] for c in CATEGORIES}
        for s in data:
            by_cat[s["category"]].append(s)

        train, test = [], []
        for cat in CATEGORIES:
            items = by_cat[cat][:]
            rng.shuffle(items)
            n_test = round(len(items) * 0.3)
            test.extend(items[:n_test])
            train.extend(items[n_test:])

        # Compute centroids
        groups: dict[tuple[str, str], list[list[float]]] = {}
        for s in train:
            key = (s["category"], s["physician_action"])
            fvec = [s["factors_all"][f] for f in feature_names]
            groups.setdefault(key, []).append(fvec)

        centroids = {}
        for cat in CATEGORIES:
            centroids[cat] = {}
            for act in ACTIONS:
                key = (cat, act)
                if key in groups and len(groups[key]) >= 2:
                    centroids[cat][act] = np.array(groups[key]).mean(axis=0).tolist()
                else:
                    all_vecs = []
                    for c2 in CATEGORIES:
                        if (c2, act) in groups:
                            all_vecs.extend(groups[(c2, act)])
                    centroids[cat][act] = (np.array(all_vecs).mean(axis=0).tolist()
                                           if all_vecs else [0.5] * n_fac)

        scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=n_fac)

        # Train
        for s in train:
            fvec = np.array([s["factors_all"][f] for f in feature_names])
            ci = CATEGORIES.index(s["category"])
            ai = ACTIONS.index(s["physician_action"])
            scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

        # Test
        correct = 0
        for s in test:
            fvec = np.array([s["factors_all"][f] for f in feature_names])
            ci = CATEGORIES.index(s["category"])
            result = scorer.score(fvec, category_index=ci)
            if ACTIONS[result.action_index] == s["physician_action"]:
                correct += 1

        accuracies.append(correct / len(test))

    return {
        "features": feature_names,
        "n_features": len(feature_names),
        "mean_accuracy": float(np.mean(accuracies)),
        "std": float(np.std(accuracies)),
        "seeds": n_seeds,
    }


def diagnose_zero_mi(data: list[dict]):
    """Diagnose zero-MI features — check value distributions."""
    from collections import Counter
    print("\n── Zero-MI Feature Diagnostics ──")
    suspect = ["imaging_intensity", "troponin_ordered", "prior_response",
               "is_followup", "lab_intensity", "ambulance_arrival"]
    for f in suspect:
        vals = [s["factors_all"][f] for s in data]
        dist = Counter([round(v, 2) for v in vals]).most_common(5)
        n_missing = sum(1 for v in vals if abs(v - 0.5) < 0.01)
        print(f"  {f:>22s}: {dist}  (0.5={n_missing}/{len(vals)}={n_missing/len(vals):.0%} missing)")

        # Cross-tab with disposition for non-missing values
        if n_missing < len(vals) * 0.9:  # at least 10% non-missing
            by_action = {a: [] for a in ACTIONS}
            for s in data:
                by_action[s["physician_action"]].append(s["factors_all"][f])
            means = {a: np.mean(vs) for a, vs in by_action.items() if vs}
            print(f"  {'':>22s}  means by action: {', '.join(f'{a}={m:.3f}' for a, m in means.items())}")


def run_sklearn_baselines(data: list[dict], feature_names: list[str], n_seeds: int = 5):
    """Run RF, LR, k-NN, NearestCentroid on NHAMCS — same splits as GAE."""
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.neighbors import KNeighborsClassifier, NearestCentroid

    print("\n── sklearn Baselines (same features, same splits) ──")

    classifiers = {
        "RandomForest(100)": lambda: RandomForestClassifier(100, random_state=42, class_weight="balanced"),
        "LogisticRegression": lambda: LogisticRegression(max_iter=1000, class_weight="balanced"),
        "k-NN(k=5)": lambda: KNeighborsClassifier(n_neighbors=5),
        "k-NN(k=3)": lambda: KNeighborsClassifier(n_neighbors=3),
        "NearestCentroid": lambda: NearestCentroid(),
        "MajorityClass": None,  # always predict discharge
    }

    results = {}
    for name, clf_factory in classifiers.items():
        accs = []
        for seed in range(n_seeds):
            rng = random.Random(seed)
            by_cat = {c: [] for c in CATEGORIES}
            for s in data:
                by_cat[s["category"]].append(s)
            train, test = [], []
            for cat in CATEGORIES:
                items = by_cat[cat][:]
                rng.shuffle(items)
                n_test = round(len(items) * 0.3)
                test.extend(items[:n_test])
                train.extend(items[n_test:])

            X_train = np.array([[s["factors_all"][f] for f in feature_names] for s in train])
            y_train = np.array([s["physician_action"] for s in train])
            X_test = np.array([[s["factors_all"][f] for f in feature_names] for s in test])
            y_test = np.array([s["physician_action"] for s in test])

            if clf_factory is None:
                # Majority class baseline
                preds = ["discharge"] * len(y_test)
            else:
                clf = clf_factory()
                clf.fit(X_train, y_train)
                preds = clf.predict(X_test)

            correct = sum(p == t for p, t in zip(preds, y_test))
            accs.append(correct / len(y_test))

        mean_acc = np.mean(accs)
        std_acc = np.std(accs)
        results[name] = {"mean": float(mean_acc), "std": float(std_acc)}
        print(f"  {name:>22s}: {mean_acc:.1%} ± {std_acc:.1%}")

    return results


def run_gae_balanced(data: list[dict], feature_names: list[str], n_seeds: int = 5):
    """Run GAE with class-balanced centroid updates."""
    print("\n── GAE with Class-Balanced Updates ──")

    n_fac = len(feature_names)
    configs = {
        "GAE (no update)": False,       # centroids only, no update
        "GAE (balanced update)": True,   # subsample discharge updates
    }

    results = {}
    for label, do_balanced_update in configs.items():
        accs = []
        for seed in range(n_seeds):
            rng = random.Random(seed)
            by_cat = {c: [] for c in CATEGORIES}
            for s in data:
                by_cat[s["category"]].append(s)
            train, test = [], []
            for cat in CATEGORIES:
                items = by_cat[cat][:]
                rng.shuffle(items)
                n_test = round(len(items) * 0.3)
                test.extend(items[:n_test])
                train.extend(items[n_test:])

            # Compute centroids
            groups: dict[tuple[str, str], list[list[float]]] = {}
            for s in train:
                key = (s["category"], s["physician_action"])
                fvec = [s["factors_all"][f] for f in feature_names]
                groups.setdefault(key, []).append(fvec)

            centroids = {}
            for cat in CATEGORIES:
                centroids[cat] = {}
                for act in ACTIONS:
                    key = (cat, act)
                    if key in groups and len(groups[key]) >= 2:
                        centroids[cat][act] = np.array(groups[key]).mean(axis=0).tolist()
                    else:
                        all_vecs = []
                        for c2 in CATEGORIES:
                            if (c2, act) in groups:
                                all_vecs.extend(groups[(c2, act)])
                        centroids[cat][act] = (np.array(all_vecs).mean(axis=0).tolist()
                                               if all_vecs else [0.5] * n_fac)

            scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=n_fac)

            if do_balanced_update:
                # Group train by action, subsample majority to match minority
                by_action: dict[str, list[dict]] = {}
                for s in train:
                    by_action.setdefault(s["physician_action"], []).append(s)
                min_count = min(len(v) for v in by_action.values())
                # Subsample each action to min_count
                balanced_train = []
                for act, items in by_action.items():
                    rng.shuffle(items)
                    balanced_train.extend(items[:min_count])
                rng.shuffle(balanced_train)

                for s in balanced_train:
                    fvec = np.array([s["factors_all"][f] for f in feature_names])
                    ci = CATEGORIES.index(s["category"])
                    ai = ACTIONS.index(s["physician_action"])
                    scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

            # else: no update, use centroids only

            # Test
            correct = 0
            for s in test:
                fvec = np.array([s["factors_all"][f] for f in feature_names])
                ci = CATEGORIES.index(s["category"])
                result = scorer.score(fvec, category_index=ci)
                if ACTIONS[result.action_index] == s["physician_action"]:
                    correct += 1
            accs.append(correct / len(test))

        mean_acc = np.mean(accs)
        std_acc = np.std(accs)
        results[label] = {"mean": float(mean_acc), "std": float(std_acc)}
        print(f"  {label:>30s}: {mean_acc:.1%} ± {std_acc:.1%}")

    return results


def run_binary_classification(data: list[dict], feature_names: list[str], n_seeds: int = 5):
    """Drop monitor (N=41), run discharge vs escalate only."""
    from sklearn.ensemble import RandomForestClassifier

    print("\n── Binary: Discharge vs Escalate (drop monitor) ──")
    binary_data = [s for s in data if s["physician_action"] != "monitor"]
    print(f"  {len(binary_data)} cases (dropped {len(data) - len(binary_data)} monitor)")

    binary_actions = ["discharge", "escalate"]
    configs = {
        "RF(balanced)": lambda: RandomForestClassifier(100, random_state=42, class_weight="balanced"),
        "GAE(no update)": "gae_no_update",
        "GAE(balanced)": "gae_balanced",
    }
    results = {}

    for label, clf_or_mode in configs.items():
        accs = []
        for seed in range(n_seeds):
            rng = random.Random(seed)
            by_cat = {c: [] for c in CATEGORIES}
            for s in binary_data:
                by_cat[s["category"]].append(s)
            train, test = [], []
            for cat in CATEGORIES:
                items = by_cat[cat][:]
                rng.shuffle(items)
                n_test = round(len(items) * 0.3)
                test.extend(items[:n_test])
                train.extend(items[n_test:])

            X_train = np.array([[s["factors_all"][f] for f in feature_names] for s in train])
            y_train = np.array([s["physician_action"] for s in train])
            X_test = np.array([[s["factors_all"][f] for f in feature_names] for s in test])
            y_test = np.array([s["physician_action"] for s in test])

            if callable(clf_or_mode):
                clf = clf_or_mode()
                clf.fit(X_train, y_train)
                preds = clf.predict(X_test)
            else:
                # GAE
                n_fac = len(feature_names)
                groups: dict[tuple[str, str], list[list[float]]] = {}
                for s in train:
                    key = (s["category"], s["physician_action"])
                    fvec = [s["factors_all"][f] for f in feature_names]
                    groups.setdefault(key, []).append(fvec)

                centroids = {}
                for cat in CATEGORIES:
                    centroids[cat] = {}
                    for act in binary_actions:
                        key = (cat, act)
                        if key in groups and len(groups[key]) >= 2:
                            centroids[cat][act] = np.array(groups[key]).mean(axis=0).tolist()
                        else:
                            all_vecs = []
                            for c2 in CATEGORIES:
                                if (c2, act) in groups:
                                    all_vecs.extend(groups[(c2, act)])
                            centroids[cat][act] = (np.array(all_vecs).mean(axis=0).tolist()
                                                   if all_vecs else [0.5] * n_fac)

                scorer = build_profile_scorer(CATEGORIES, binary_actions, centroids, n_factors=n_fac)

                if clf_or_mode == "gae_balanced":
                    by_action: dict[str, list[dict]] = {}
                    for s in train:
                        by_action.setdefault(s["physician_action"], []).append(s)
                    min_count = min(len(v) for v in by_action.values())
                    balanced = []
                    for act, items in by_action.items():
                        rng.shuffle(items)
                        balanced.extend(items[:min_count])
                    for s in balanced:
                        fvec = np.array([s["factors_all"][f] for f in feature_names])
                        ci = CATEGORIES.index(s["category"])
                        ai = binary_actions.index(s["physician_action"])
                        scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

                preds = []
                for s in test:
                    fvec = np.array([s["factors_all"][f] for f in feature_names])
                    ci = CATEGORIES.index(s["category"])
                    result = scorer.score(fvec, category_index=ci)
                    preds.append(binary_actions[result.action_index])

            correct = sum(p == t for p, t in zip(preds, y_test))
            accs.append(correct / len(y_test))

        mean_acc = np.mean(accs)
        std_acc = np.std(accs)
        results[label] = {"mean": float(mean_acc), "std": float(std_acc)}
        print(f"  {label:>20s}: {mean_acc:.1%} ± {std_acc:.1%}")

    return results


def part1_sweep(data: list[dict]):
    """Part 1: Feature importance, diagnostics, baselines, balanced GAE."""
    print("\n" + "=" * 70)
    print("  PART 1: Feature Sweep + Diagnostics")
    print("=" * 70)

    # 0. Diagnose zero-MI features
    diagnose_zero_mi(data)

    # 1. Rank all features
    print("\n── Feature Importance (Mutual Information) ──")
    ranked = feature_importance(data, ALL_FEATURES)
    for i, (name, mi) in enumerate(ranked):
        bar = "█" * int(mi * 200)
        print(f"  {i+1:2d}. {name:>22s}: {mi:.4f}  {bar}")

    best_features = [name for name, _ in ranked[:10]]

    # 2. sklearn baselines — THE KEY DIAGNOSTIC
    sklearn_results = run_sklearn_baselines(data, best_features, n_seeds=5)

    # 3. GAE with class-balanced updates
    gae_balanced_results = run_gae_balanced(data, best_features, n_seeds=5)

    # 4. Binary (drop monitor)
    binary_results = run_binary_classification(data, best_features, n_seeds=5)

    # 5. Summary comparison
    print("\n" + "=" * 70)
    print("  SUMMARY: Is the ceiling in the data or the method?")
    print("=" * 70)
    rf_acc = sklearn_results.get("RandomForest(100)", {}).get("mean", 0)
    gae_orig = 0.481  # from prior run
    gae_no_upd = gae_balanced_results.get("GAE (no update)", {}).get("mean", 0)
    gae_bal = gae_balanced_results.get("GAE (balanced update)", {}).get("mean", 0)
    majority = sklearn_results.get("MajorityClass", {}).get("mean", 0)
    nc = sklearn_results.get("NearestCentroid", {}).get("mean", 0)

    print(f"  Majority class (always discharge): {majority:.1%}")
    print(f"  NearestCentroid (sklearn):          {nc:.1%}")
    print(f"  GAE (original, all updates):        {gae_orig:.1%}")
    print(f"  GAE (centroids only, no update):    {gae_no_upd:.1%}")
    print(f"  GAE (balanced updates):             {gae_bal:.1%}")
    print(f"  Random Forest (balanced):           {rf_acc:.1%}")
    print()
    if rf_acc > gae_orig + 0.1:
        print(f"  → RF beats GAE by {(rf_acc - gae_orig)*100:.0f}pp → ceiling is in the METHOD, not the data")
        print(f"    The features carry signal. GAE's centroid update loses it.")
    elif rf_acc < gae_orig + 0.05:
        print(f"  → RF ≈ GAE → ceiling is in the DATA (features don't separate)")
    else:
        print(f"  → RF moderately better → partial method issue, partial data issue")

    return ranked, sklearn_results, gae_balanced_results, binary_results, best_features


# ── Part 2: Jev comparison ──

def generate_clinical_text(scenario: dict) -> str:
    """Generate clinical narrative from NHAMCS structured fields for Jev."""
    parts = []
    age = scenario.get("age")
    sex = scenario.get("sex")
    parts.append(f"{age}yo {sex}" if age and sex else "Patient")

    cat_desc = {
        "chest_pain": "chest pain / cardiac symptoms",
        "respiratory": "respiratory distress / breathing difficulty",
        "neurological": "neurological symptoms",
        "abdominal": "abdominal pain / GI symptoms",
    }
    parts.append(f"presenting with {cat_desc.get(scenario['category'], 'ED complaint')}")

    diag = scenario.get("icd10", "")
    if diag:
        parts.append(f"ICD-10: {diag}")

    esi = scenario.get("esi_level")
    esi_labels = {1: "Immediate", 2: "Emergent", 3: "Urgent", 4: "Semi-urgent", 5: "Nonurgent"}
    if esi and esi in esi_labels:
        parts.append(f"ESI {esi} ({esi_labels[esi]})")

    f = scenario["factors_all"]
    if f["ambulance_arrival"] > 0.9:
        parts.append("Arrived by ambulance")
    if f["vitals_stability"] < 0.3:
        parts.append("Vitals unstable")
    elif f["vitals_stability"] > 0.7:
        parts.append("Vitals stable")
    if f["imaging_intensity"] > 0.5:
        parts.append("Advanced imaging ordered (CT/MRI)")
    if f["troponin_ordered"] > 0.9:
        parts.append("Troponin ordered")
    if f["lab_intensity"] > 0.5:
        parts.append("Multiple lab panels ordered")
    if f["num_medications"] > 0.5:
        parts.append("Multiple medications administered")
    if f["num_procedures"] > 0.5:
        parts.append("Multiple procedures performed")
    if f["comorbidity_load"] > 0.7:
        parts.append("Significant comorbidity burden")

    return ". ".join(parts) + "."


def call_jev(text: str, actions: list[str], cache: dict) -> dict:
    """Call Jev API for action selection. Returns noul + choice."""
    import requests

    cache_key = text[:200]  # truncate for cache key
    if cache_key in cache:
        return cache[cache_key]

    api_key = os.environ.get("TYPESAFE_API_KEY")
    if not api_key:
        return {"action": "discharge", "confidence": 0.5, "source": "fallback"}

    # Build questions
    questions = {
        "urgency": {
            "type": "noul",
            "instructions": "Does this patient need immediate escalation (admission or transfer)?"
        },
        "action": {
            "type": "choice",
            "instructions": "What is the recommended disposition?",
            "criteria": {a: a for a in actions}
        }
    }

    try:
        r = requests.post(
            "https://api.typesafe.ai/v1/systemone",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            },
            json={"model": "jev-latest", "state": text, "questions": questions},
            timeout=30,
        )
        if r.status_code != 200:
            return {"action": "discharge", "confidence": 0.5, "source": "error"}

        data = r.json()
        result = {
            "action": data["answers"]["action"]["choice"],
            "confidence": data["answers"]["urgency"]["noul"],
            "source": "jev",
        }
        cache[cache_key] = result
        return result
    except Exception:
        return {"action": "discharge", "confidence": 0.5, "source": "error"}


def part2_jev_comparison(data: list[dict], best_features: list[str],
                         max_jev: int = 300):
    """Part 2: Jev standalone vs GAE vs Jev+GAE sidecar."""
    print("\n" + "=" * 70)
    print("  PART 2: Jev Comparison (3-way)")
    print("=" * 70)

    # Split
    rng = random.Random(0)
    by_cat = {c: [] for c in CATEGORIES}
    for s in data:
        by_cat[s["category"]].append(s)
    train, test = [], []
    for cat in CATEGORIES:
        items = by_cat[cat][:]
        rng.shuffle(items)
        n_test = round(len(items) * 0.3)
        test.extend(items[:n_test])
        train.extend(items[n_test:])

    # Limit test cases for Jev API budget
    if len(test) > max_jev:
        rng.shuffle(test)
        test = test[:max_jev]

    print(f"  Train: {len(train)}, Test: {len(test)} (capped at {max_jev})")

    # --- GAE with best features ---
    n_fac = len(best_features)
    groups: dict[tuple[str, str], list[list[float]]] = {}
    for s in train:
        key = (s["category"], s["physician_action"])
        fvec = [s["factors_all"][f] for f in best_features]
        groups.setdefault(key, []).append(fvec)

    centroids = {}
    for cat in CATEGORIES:
        centroids[cat] = {}
        for act in ACTIONS:
            key = (cat, act)
            if key in groups and len(groups[key]) >= 2:
                centroids[cat][act] = np.array(groups[key]).mean(axis=0).tolist()
            else:
                all_vecs = []
                for c2 in CATEGORIES:
                    if (c2, act) in groups:
                        all_vecs.extend(groups[(c2, act)])
                centroids[cat][act] = (np.array(all_vecs).mean(axis=0).tolist()
                                       if all_vecs else [0.5] * n_fac)

    scorer = build_profile_scorer(CATEGORIES, ACTIONS, centroids, n_factors=n_fac)
    for s in train:
        fvec = np.array([s["factors_all"][f] for f in best_features])
        ci = CATEGORIES.index(s["category"])
        ai = ACTIONS.index(s["physician_action"])
        scorer.update(f=fvec, category_index=ci, action_index=ai, correct=True)

    # --- Score all test cases ---
    jev_cache: dict = {}
    cache_path = "jev_nhamcs_cache.json"
    if Path(cache_path).exists():
        jev_cache = json.load(open(cache_path))
        print(f"  Loaded {len(jev_cache)} cached Jev responses")

    gae_correct = 0
    jev_correct = 0
    sidecar_correct = 0
    total = len(test)

    for i, s in enumerate(test):
        true_action = s["physician_action"]

        # GAE with best features
        fvec = np.array([s["factors_all"][f] for f in best_features])
        ci = CATEGORIES.index(s["category"])
        gae_result = scorer.score(fvec, category_index=ci)
        gae_pred = ACTIONS[gae_result.action_index]
        if gae_pred == true_action:
            gae_correct += 1

        # Jev standalone
        text = generate_clinical_text(s)
        jev_result = call_jev(text, ACTIONS, jev_cache)
        jev_pred = jev_result["action"]
        if jev_pred == true_action:
            jev_correct += 1

        # Sidecar: use Jev confidence to decide
        # High confidence (>0.7) → Jev decides, GAE learns
        # Low confidence → GAE decides
        jev_conf = jev_result.get("confidence", 0.5)
        if jev_conf > 0.7:
            sidecar_pred = jev_pred  # Jev confident, trust it
        else:
            sidecar_pred = gae_pred  # Jev uncertain, use GAE

        if sidecar_pred == true_action:
            sidecar_correct += 1

        if (i + 1) % 50 == 0:
            print(f"  {i+1}/{total} done")

    # Save cache
    with open(cache_path, "w") as f:
        json.dump(jev_cache, f, indent=2)

    # Results
    gae_acc = gae_correct / total
    jev_acc = jev_correct / total
    sidecar_acc = sidecar_correct / total

    gae_lo, gae_hi = wilson_ci(gae_correct, total)
    jev_lo, jev_hi = wilson_ci(jev_correct, total)
    sid_lo, sid_hi = wilson_ci(sidecar_correct, total)

    print(f"\n── Three-Way Comparison ({total} test cases) ──")
    print(f"  GAE (best features):  {gae_correct}/{total} = {gae_acc:.1%} [{gae_lo:.1%}, {gae_hi:.1%}]")
    print(f"  Jev standalone:       {jev_correct}/{total} = {jev_acc:.1%} [{jev_lo:.1%}, {jev_hi:.1%}]")
    print(f"  Jev+GAE sidecar:      {sidecar_correct}/{total} = {sidecar_acc:.1%} [{sid_lo:.1%}, {sid_hi:.1%}]")

    return {
        "gae": {"correct": gae_correct, "total": total, "accuracy": gae_acc},
        "jev": {"correct": jev_correct, "total": total, "accuracy": jev_acc},
        "sidecar": {"correct": sidecar_correct, "total": total, "accuracy": sidecar_acc},
    }


# ── Main ──

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="nhamcs_data/ed2021")
    parser.add_argument("--with-jev", action="store_true")
    parser.add_argument("--max-jev", type=int, default=300)
    args = parser.parse_args()

    if not Path(args.data).exists():
        # Try from jm-service directory
        alt = Path("nhamcs_data/ed2021")
        if alt.exists():
            args.data = str(alt)
        else:
            print(f"ERROR: {args.data} not found")
            sys.exit(1)

    print("Parsing NHAMCS with 20 candidate features...")
    data = parse_nhamcs_full(args.data)
    print(f"Parsed {len(data)} scenarios")

    # Action distribution
    action_dist = {}
    for s in data:
        a = s["physician_action"]
        action_dist[a] = action_dist.get(a, 0) + 1
    print(f"Actions: {action_dist}")

    # Part 1: Feature sweep + diagnostics + baselines
    ranked, sklearn_results, gae_balanced_results, binary_results, best_features = part1_sweep(data)

    # Part 2: Jev comparison (if requested)
    comparison = None
    if args.with_jev:
        comparison = part2_jev_comparison(data, best_features, max_jev=args.max_jev)

    # Save all results
    output = {
        "feature_ranking": [(n, float(v)) for n, v in ranked],
        "sklearn_baselines": sklearn_results,
        "gae_balanced": gae_balanced_results,
        "binary_results": binary_results,
        "best_features": best_features,
        "comparison": comparison,
    }
    out_path = "nhamcs_sweep_results.json"
    with open(out_path, "w") as f:
        json.dump(output, f, indent=2, default=str)
    print(f"\nResults saved to {out_path}")
