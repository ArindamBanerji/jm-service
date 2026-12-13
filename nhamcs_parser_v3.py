#!/usr/bin/env python3
"""
NHAMCS 2021 ED Parser — Extract clinical triage scenarios from CDC data.

Reads the fixed-width ed2021 file (16,207 records, 2,383 chars/line),
extracts vitals, triage, demographics, diagnosis, and disposition,
maps them to the same 4-category / 4-action schema used in
synthetic_clinical_200.json, and outputs nhamcs_clinical_1000.json.

Data source: CDC NHAMCS 2021 Emergency Department Public-Use File
https://ftp.cdc.gov/pub/Health_Statistics/nchs/Datasets/NHAMCS/

Column positions from doc21-ed-508.pdf (1-indexed, inclusive).
"""

import json
import random
import sys
from pathlib import Path
from typing import Optional

# ── Column positions (1-indexed, converted to 0-indexed slices) ──

def col(start: int, end: int) -> slice:
    """Convert 1-indexed inclusive positions to 0-indexed Python slice."""
    return slice(start - 1, end)

# Vitals
COL_TEMPF   = col(48, 51)    # Temperature (°F), 4 chars, implied decimal
COL_PULSE   = col(52, 54)    # Pulse rate, 3 chars
COL_RESPR   = col(55, 57)    # Respiratory rate, 3 chars
COL_BPSYS   = col(58, 60)    # Systolic BP, 3 chars
COL_BPDIAS  = col(61, 63)    # Diastolic BP, 3 chars
COL_POPCT   = col(64, 66)    # SpO2 %, 3 chars

# Triage & Pain
COL_IMMEDR  = col(67, 68)    # Immediacy (ESI): 1-5, -9=blank
COL_PAIN    = col(69, 70)    # Pain scale 0-10, -9=blank

# Demographics
COL_AGE     = col(16, 18)    # Age in years, 3 chars
COL_SEX     = col(25, 25)    # 1=Female, 2=Male

# Diagnosis (ICD-10-CM, first 4 chars)
COL_DIAG1   = col(122, 128)  # Primary diagnosis, up to 7 chars
COL_DIAG2   = col(129, 135)  # Second diagnosis
COL_DIAG3   = col(136, 142)  # Third diagnosis
COL_DIAG4   = col(143, 149)  # Fourth diagnosis
COL_DIAG5   = col(150, 156)  # Fifth diagnosis

# Reason for visit
COL_RFV1    = col(73, 77)    # Reason for visit code 1

# Disposition flags (each 1 char: 0=No, 1=Yes)
COL_NOFU     = col(486, 486)   # No follow-up planned
COL_RETRNED  = col(487, 487)   # Return to ED
COL_RETREFFU = col(488, 488)   # Return/refer to physician
COL_LWBS     = col(489, 489)   # Left without being seen
COL_LBTC     = col(490, 490)   # Left before treatment complete
COL_LEFTAMA  = col(491, 491)   # Left against medical advice
COL_DOA      = col(492, 492)   # Dead on arrival
COL_DIEDED   = col(493, 493)   # Died in ED
COL_TRANNH   = col(494, 494)   # Transfer to nursing home
COL_TRANPSYC = col(495, 495)   # Transfer to psych facility
COL_TRANOTH  = col(496, 496)   # Transfer to other facility
COL_ADMITHOS = col(497, 497)   # Admitted to hospital
COL_OBSHOS   = col(498, 498)   # Admitted to observation
COL_OBSDIS   = col(499, 499)   # Observation then discharged
COL_OTHDISP  = col(500, 500)   # Other disposition

# Admit detail
COL_ADMIT    = col(501, 502)   # 1=Critical care, 2=Stepdown, etc.

# Visit context
COL_SEEN72   = col(44, 44)    # Seen within 72 hours: 1=Yes, 2=No
COL_EPISODE  = col(45, 45)    # Episode: 1=Initial, 2=Follow-up, 3=Unknown

# Total diagnoses
COL_TOTDIAG  = col(170, 171)  # Total number of diagnoses listed


# ── ICD-10 category mapping ──

def icd10_to_category(diag: str) -> Optional[str]:
    """Map ICD-10-CM code to one of 4 clinical categories."""
    if not diag or len(diag) < 3:
        return None
    prefix = diag[:3].upper()

    # Chest pain / cardiac: I20-I52, R00-R01, R07
    if prefix[0] == 'I':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 20 <= num <= 52:
            return "chest_pain"
    if prefix in ('R00', 'R01', 'R07'):
        return "chest_pain"

    # Respiratory: J00-J99, R04-R06
    if prefix[0] == 'J':
        return "respiratory"
    if prefix in ('R04', 'R05', 'R06'):
        return "respiratory"

    # Neurological: G00-G99, R20-R29, R40-R42, R51, R55-R56
    if prefix[0] == 'G':
        return "neurological"
    if prefix[0] == 'R':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 20 <= num <= 29:
            return "neurological"
        if 40 <= num <= 42:
            return "neurological"
        if num == 51 or num in (55, 56):
            return "neurological"

    # Abdominal: K00-K93, R10-R19
    if prefix[0] == 'K':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 0 <= num <= 93:
            return "abdominal"
    if prefix[0] == 'R':
        num = int(prefix[1:]) if prefix[1:].isdigit() else -1
        if 10 <= num <= 19:
            return "abdominal"

    return None


# ── Disposition mapping ──

def disposition_to_action(line: str) -> Optional[str]:
    """Map NHAMCS disposition flags to one of 3 actions. Returns None to exclude.

    3-action schema matches real ED triage:
      discharge — sent home (with or without follow-up)
      escalate  — admitted, transferred (any facility)
      monitor   — observation, return to ED
    """
    def flag(s: slice) -> bool:
        v = line[s].strip()
        return v == '1'

    # Exclude: left, DOA, died
    if any(flag(s) for s in [COL_LWBS, COL_LBTC, COL_LEFTAMA, COL_DOA, COL_DIEDED]):
        return None

    # Escalate: admitted to hospital, any transfer (psychiatric, nursing, other)
    # In real ED triage, all transfers and admissions = escalation
    if flag(COL_ADMITHOS) or flag(COL_TRANOTH) or flag(COL_TRANPSYC) or flag(COL_TRANNH):
        return "escalate"

    # Monitor: return to ED, admitted to observation (not yet discharged)
    if flag(COL_RETRNED) or flag(COL_OBSHOS):
        return "monitor"

    # Discharge: no follow-up, referred to physician (GP follow-up = discharged),
    # observation then discharged, other disposition
    if flag(COL_NOFU) or flag(COL_RETREFFU) or flag(COL_OBSDIS) or flag(COL_OTHDISP):
        return "discharge"

    return None


# ── Factor extraction ──

def safe_int(line: str, s: slice, blank_vals: set = {-9, -8, -7, 998, 999}) -> Optional[int]:
    """Extract integer from fixed-width field, treating blanks/unknowns as None."""
    raw = line[s].strip()
    if not raw or raw == '.' or raw == '-':
        return None
    try:
        v = int(raw)
        if v in blank_vals:
            return None
        return v
    except ValueError:
        return None


def safe_float_temp(line: str, s: slice) -> Optional[float]:
    """Extract temperature — stored as 4 digits with implied decimal (e.g., 0986 = 98.6)."""
    raw = line[s].strip()
    if not raw or raw == '.' or len(raw) < 3:
        return None
    try:
        v = int(raw)
        if v <= 0 or v >= 1100:
            return None
        return v / 10.0  # 0986 → 98.6
    except ValueError:
        return None


def normalize(value: Optional[float], low: float, high: float) -> float:
    """Normalize a value to [0, 1]. Returns 0.5 for None (missing)."""
    if value is None:
        return 0.5
    if high == low:
        return 0.5
    return max(0.0, min(1.0, (value - low) / (high - low)))


def extract_factors(line: str) -> dict:
    """Extract 6 normalized factors from a NHAMCS record."""

    # Vitals
    temp = safe_float_temp(line, COL_TEMPF)
    pulse = safe_int(line, COL_PULSE)
    respr = safe_int(line, COL_RESPR)
    bpsys = safe_int(line, COL_BPSYS)
    bpdias = safe_int(line, COL_BPDIAS)
    spo2 = safe_int(line, COL_POPCT)

    # vitals_stability: higher = more stable (normal)
    # Invert abnormality: normal vitals → high stability
    temp_norm = 1.0 - normalize(abs(temp - 98.6) if temp else None, 0, 5)  # deviation from 98.6
    pulse_norm = 1.0 - normalize(abs(pulse - 80) if pulse else None, 0, 100)  # deviation from 80
    respr_norm = 1.0 - normalize(abs(respr - 16) if respr else None, 0, 30)  # deviation from 16
    bp_norm = 1.0 - normalize(abs(bpsys - 120) if bpsys else None, 0, 100) if bpsys else 0.5
    spo2_norm = normalize(spo2, 80, 100) if spo2 else 0.5  # higher SpO2 = more stable

    vitals_stability = (temp_norm + pulse_norm + respr_norm + bp_norm + spo2_norm) / 5.0

    # lab_trend: use total diagnosis count as proxy for complexity
    totdiag = safe_int(line, COL_TOTDIAG)
    lab_trend = 1.0 - normalize(totdiag, 0, 15) if totdiag is not None else 0.5

    # comorbidity_load: age-weighted + diagnosis count
    age = safe_int(line, COL_AGE)
    age_factor = normalize(age, 0, 100) if age is not None else 0.5
    diag_factor = normalize(totdiag, 0, 10) if totdiag is not None else 0.5
    comorbidity_load = 0.6 * age_factor + 0.4 * diag_factor

    # prior_response: seen within 72h + episode type
    seen72 = safe_int(line, COL_SEEN72)
    episode = safe_int(line, COL_EPISODE)
    prior = 0.5
    if seen72 == 1:  # Seen within 72h = likely not responding well
        prior = 0.3
    elif seen72 == 2:
        prior = 0.7
    if episode == 2:  # Follow-up visit
        prior = max(0.0, prior - 0.2)
    prior_response = prior

    # time_since_onset: ESI triage level (1=immediate → 1.0, 5=nonurgent → 0.0)
    immedr = safe_int(line, COL_IMMEDR)
    if immedr is not None and 1 <= immedr <= 5:
        time_since_onset = 1.0 - (immedr - 1) / 4.0  # ESI 1→1.0, ESI 5→0.0
    else:
        time_since_onset = 0.5

    # escalation_signal: pain + triage urgency
    pain = safe_int(line, COL_PAIN)
    pain_norm = normalize(pain, 0, 10) if pain is not None else 0.5
    escalation_signal = 0.5 * pain_norm + 0.5 * time_since_onset

    return {
        "vitals_stability": round(vitals_stability, 4),
        "lab_trend": round(lab_trend, 4),
        "comorbidity_load": round(comorbidity_load, 4),
        "prior_response": round(prior_response, 4),
        "time_since_onset": round(time_since_onset, 4),
        "escalation_signal": round(escalation_signal, 4),
    }


def extract_diagnosis(line: str) -> str:
    """Extract primary ICD-10-CM diagnosis code."""
    raw = line[COL_DIAG1].strip()
    # Remove trailing dashes/dots
    return raw.rstrip('-. ')


def build_clinical_text(factors: dict, category: str, age: Optional[int],
                        sex: Optional[int], diag: str, immedr: Optional[int]) -> str:
    """Generate a clinical summary text from the structured fields."""
    parts = []

    # Demographics
    age_str = f"{age}yo" if age else "Adult"
    sex_str = "female" if sex == 1 else "male" if sex == 2 else "patient"
    parts.append(f"{age_str} {sex_str}")

    # Chief complaint by category
    complaints = {
        "chest_pain": "presenting with chest pain / cardiac symptoms",
        "respiratory": "presenting with respiratory distress / breathing difficulty",
        "neurological": "presenting with neurological symptoms",
        "abdominal": "presenting with abdominal pain / GI symptoms",
    }
    parts.append(complaints.get(category, "presenting to ED"))

    # ICD-10 code
    if diag:
        parts.append(f"(ICD-10: {diag})")

    # Triage level
    esi_labels = {1: "Immediate", 2: "Emergent", 3: "Urgent", 4: "Semi-urgent", 5: "Nonurgent"}
    if immedr and immedr in esi_labels:
        parts.append(f"ESI {immedr} ({esi_labels[immedr]})")

    # Vitals narrative
    vs = factors["vitals_stability"]
    if vs < 0.3:
        parts.append("Vitals unstable")
    elif vs < 0.5:
        parts.append("Vitals borderline")
    elif vs > 0.7:
        parts.append("Vitals stable")

    # Acuity
    es = factors["escalation_signal"]
    if es > 0.7:
        parts.append("High acuity presentation")
    elif es > 0.5:
        parts.append("Moderate acuity")

    # Comorbidity
    cl = factors["comorbidity_load"]
    if cl > 0.7:
        parts.append("Significant comorbidity burden")
    elif cl > 0.5:
        parts.append("Moderate comorbidities")

    # Prior visits
    pr = factors["prior_response"]
    if pr < 0.4:
        parts.append("Recent ED visit / poor prior response")

    return ". ".join(parts) + "."


def assign_difficulty(factors: dict, action: str) -> str:
    """Assign difficulty based on how clear-cut the disposition is."""
    es = factors["escalation_signal"]
    vs = factors["vitals_stability"]

    if action == "discharge" and vs > 0.7 and es < 0.3:
        return "easy"
    if action == "escalate" and vs < 0.3 and es > 0.7:
        return "easy"
    if action == "monitor":
        return "hard"  # monitor is always ambiguous
    if action == "refer_specialist":
        return "medium"

    # Middle range = medium/hard
    if 0.35 < vs < 0.65 or 0.35 < es < 0.65:
        return "hard"
    return "medium"


# ── Main parser ──

def parse_nhamcs(data_path: str, max_per_category: int = 250,
                 target_total: int = 1000, seed: int = 42) -> list[dict]:
    """Parse NHAMCS ed2021 file and return structured scenarios."""

    rng = random.Random(seed)
    by_category: dict[str, list[dict]] = {
        "chest_pain": [], "respiratory": [], "neurological": [], "abdominal": []
    }

    skipped = {"no_category": 0, "no_disposition": 0, "excluded": 0, "missing_vitals": 0}

    with open(data_path, "r") as f:
        for line_num, line in enumerate(f, 1):
            if len(line.strip()) < 500:
                continue  # skip short/malformed lines

            # Extract diagnosis and map to category
            diag = extract_diagnosis(line)
            category = icd10_to_category(diag)
            if category is None:
                skipped["no_category"] += 1
                continue

            # Map disposition to action
            action = disposition_to_action(line)
            if action is None:
                skipped["no_disposition"] += 1
                continue

            # Extract factors
            factors = extract_factors(line)

            # Check for too many missing vitals (all at 0.5 = all missing)
            missing_count = sum(1 for v in factors.values() if v == 0.5)
            if missing_count >= 5:
                skipped["missing_vitals"] += 1
                continue

            # Demographics
            age = safe_int(line, COL_AGE)
            sex = safe_int(line, COL_SEX)
            immedr = safe_int(line, COL_IMMEDR)

            # Build text
            text = build_clinical_text(factors, category, age, sex, diag, immedr)
            difficulty = assign_difficulty(factors, action)

            scenario = {
                "id": f"NHAMCS-{line_num:05d}",
                "category": category,
                "physician_action": action,
                "difficulty": difficulty,
                "text": text,
                "factors": factors,
                "source": "NHAMCS-2021-ED",
                "icd10": diag,
                "age": age,
                "sex": "F" if sex == 1 else "M" if sex == 2 else None,
                "esi_level": immedr,
            }

            if len(by_category[category]) < max_per_category:
                by_category[category].append(scenario)

    # Report extraction stats
    total_extracted = sum(len(v) for v in by_category.values())
    print(f"\n{'='*60}")
    print(f"NHAMCS 2021 ED Parser — Extraction Report")
    print(f"{'='*60}")
    print(f"  Total records: 16,207")
    print(f"  Extracted: {total_extracted}")
    print(f"  Skipped:")
    for reason, count in skipped.items():
        print(f"    {reason}: {count}")
    print(f"\n  By category:")
    for cat, items in by_category.items():
        actions: dict[str, int] = {}
        for item in items:
            a = item["physician_action"]
            actions[a] = actions.get(a, 0) + 1
        print(f"    {cat}: {len(items)} — {actions}")

    # Balance: take equal per category, up to target_total
    per_cat = target_total // 4
    result = []
    for cat in ["chest_pain", "respiratory", "neurological", "abdominal"]:
        items = by_category[cat]
        rng.shuffle(items)
        taken = items[:per_cat]
        result.extend(taken)
        print(f"\n  Selected {len(taken)} {cat} (of {len(items)} available)")

    # Shuffle final set
    rng.shuffle(result)

    # Difficulty distribution
    diff_counts: dict[str, int] = {}
    action_counts: dict[str, int] = {}
    for s in result:
        d = s["difficulty"]
        diff_counts[d] = diff_counts.get(d, 0) + 1
        a = s["physician_action"]
        action_counts[a] = action_counts.get(a, 0) + 1

    print(f"\n  Final dataset: {len(result)} scenarios")
    print(f"  Difficulty: {diff_counts}")
    print(f"  Actions: {action_counts}")

    # Age distribution
    ages = [s["age"] for s in result if s["age"] is not None]
    if ages:
        print(f"  Age: min={min(ages)}, max={max(ages)}, mean={sum(ages)/len(ages):.1f}")

    # ESI distribution
    esis = [s["esi_level"] for s in result if s["esi_level"] is not None]
    if esis:
        esi_dist: dict[int, int] = {}
        for e in esis:
            esi_dist[e] = esi_dist.get(e, 0) + 1
        print(f"  ESI: {dict(sorted(esi_dist.items()))}")

    return result


if __name__ == "__main__":
    # Default paths
    data_path = "nhamcs_data/ed2021"
    output_path = "nhamcs_clinical_1000.json"

    if len(sys.argv) > 1:
        data_path = sys.argv[1]
    if len(sys.argv) > 2:
        output_path = sys.argv[2]

    if not Path(data_path).exists():
        print(f"ERROR: {data_path} not found")
        print(f"Expected at: jm-service/nhamcs_data/ed2021")
        sys.exit(1)

    scenarios = parse_nhamcs(data_path, max_per_category=250, target_total=1000)

    # Write JSON
    with open(output_path, "w") as f:
        json.dump(scenarios, f, indent=2)

    print(f"\n  Written to: {output_path}")
    print(f"  Format matches synthetic_clinical_200.json")

    # Verify format compatibility
    sample = scenarios[0]
    required_keys = {"id", "category", "physician_action", "difficulty", "text", "factors"}
    factor_keys = {"vitals_stability", "lab_trend", "comorbidity_load",
                   "prior_response", "time_since_onset", "escalation_signal"}
    assert required_keys.issubset(sample.keys()), f"Missing keys: {required_keys - sample.keys()}"
    assert factor_keys == set(sample["factors"].keys()), f"Factor mismatch: {factor_keys ^ set(sample['factors'].keys())}"
    print(f"  Format verified ✓")
