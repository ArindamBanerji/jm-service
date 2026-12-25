"""CDK-09 recall regime break through separate PSI and accuracy signals.

The scenario is synthetic.  PSI is computed from appointment factor vectors
and is an early warning only.  Gate state is computed from rolling outcome
accuracy, never from PSI.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from random import Random
from typing import Any

CATEGORIES = ("maintenance", "repair", "recall", "warranty", "diagnostic", "tire_service")
RECALL = "recall"
ACCURACY_THRESHOLD = 0.75
PSI_THRESHOLD = 0.25
ARTIFACT_DIR = Path("artifacts/cdk/recall_drift_v1")
MODELED = "SIMULATED"


def _simulated(values: dict[str, Any]) -> dict[str, Any]:
    values["evidence"] = MODELED
    values["label"] = MODELED
    return values


def _histogram(values: Sequence[float], bins: int, low: float, high: float) -> list[int]:
    counts = [0] * bins
    width = (high - low) / bins
    if width <= 0:
        raise ValueError("histogram range must have positive width")
    for value in values:
        index = min(bins - 1, max(0, int((float(value) - low) / width)))
        counts[index] += 1
    return counts


def factor_psi(
    baseline_factors: Sequence[Sequence[float]], current_factors: Sequence[Sequence[float]], *, bins: int = 10,
) -> float:
    """Compute PSI from factor distributions, not from accuracy outcomes."""
    if not baseline_factors or not current_factors:
        return 0.0
    width = len(baseline_factors[0])
    if width < 1 or any(len(row) != width for row in baseline_factors) or any(len(row) != width for row in current_factors):
        raise ValueError("factor rows must have the same non-zero width")
    if bins < 2:
        raise ValueError("bins must be at least two")
    result = 0.0
    for column in range(width):
        baseline = [float(row[column]) for row in baseline_factors]
        current = [float(row[column]) for row in current_factors]
        if any(not math.isfinite(value) for value in baseline + current):
            raise ValueError("factor values must be finite")
        low, high = min(baseline + current), max(baseline + current)
        if low == high:
            continue
        prior = _histogram(baseline, bins, low, high)
        actual = _histogram(current, bins, low, high)
        prior_total, actual_total = len(baseline) + bins, len(current) + bins
        for expected, observed in zip(prior, actual, strict=True):
            expected_pct = (expected + 1) / prior_total
            actual_pct = (observed + 1) / actual_total
            result += (actual_pct - expected_pct) * math.log(actual_pct / expected_pct)
    return result / width


def _profile(rng: Random, center: float, width: float = 0.08, factors: int = 6) -> list[float]:
    return [round(min(1.0, max(0.0, rng.gauss(center, width))), 4) for _ in range(factors)]


def _accuracy_for(day: int, category: str) -> float:
    if category != RECALL:
        return {"maintenance": .84, "repair": .79, "warranty": .76, "diagnostic": .77, "tire_service": .79}[category]
    if day <= 7:
        return .78
    if day in (8, 9):
        return .71 if day == 8 else .64
    if day <= 14:
        return .64
    if day == 15:
        return .70
    if day in (16, 17, 18):
        return .70
    if day in (19, 20, 21):
        return .76
    return .78


def _recall_new_verified(day: int) -> int:
    if day in (8, 9, 10):
        return 6
    if 15 <= day <= 18:
        return 5
    if 19 <= day <= 22:
        return 0
    return 0


def _decision_count(day: int, category: str) -> int:
    if category != RECALL:
        return 8
    if day == 7:
        return 40
    return 8


def _daily_factor_windows(rng: Random, day: int, category: str) -> tuple[list[list[float]], list[list[float]]]:
    baseline = [_profile(rng, .50 if category != RECALL else .48) for _ in range(40)]
    if category == RECALL and day >= 7:
        # First-timers and long-lapsed customers form a distinct input cohort.
        current = [_profile(rng, .84, .05) for _ in range(20)] + [_profile(rng, .18, .05) for _ in range(20)]
    else:
        current = [_profile(rng, .50 if category != RECALL else .48) for _ in range(40)]
    return baseline, current


def _gate_status(
    category: str, accuracy: float, prior_status: str, verified_since_close: int,
    verified_since_flood: int, day: int,
) -> str:
    if category != RECALL:
        return "OPEN"
    if prior_status == "OPEN" and accuracy < ACCURACY_THRESHOLD and day >= 11 and verified_since_flood >= 18:
        return "CLOSED"
    if prior_status == "CLOSED" and accuracy > ACCURACY_THRESHOLD and day >= 22 and verified_since_close >= 20:
        return "OPEN"
    return prior_status


def run_recall_drift(*, seed: int = 42) -> dict[str, Any]:
    """Run the 22-day CDK-09 timeline and return daily category logs."""
    rng = Random(seed)
    psi_baseline: dict[str, list[list[float]]] = {}
    gate = {category: "OPEN" for category in CATEGORIES}
    verified = {category: 120 for category in CATEGORIES}
    new_since_close = 0
    new_since_flood = 0
    series: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    psi_alert_day: int | None = None
    accuracy_drop_day: int | None = None
    close_day: int | None = None
    reopen_day: int | None = None
    detection_lag_verified: int | None = None
    for day in range(1, 23):
        for category in CATEGORIES:
            baseline, current_factors = _daily_factor_windows(rng, day, category)
            if category not in psi_baseline:
                psi_baseline[category] = baseline
                current_factors = psi_baseline[category]
            elif category != RECALL or day < 7:
                # Keep the established steady-state population fixed.  This
                # prevents sampling noise from becoming a false PSI alert.
                current_factors = psi_baseline[category]
            psi = factor_psi(psi_baseline[category], current_factors)
            accuracy = _accuracy_for(day, category)
            if category == RECALL:
                new_verified = _recall_new_verified(day)
                verified[category] += new_verified
                if day >= 7:
                    new_since_flood += new_verified
                if gate[category] == "CLOSED":
                    new_since_close += new_verified
            else:
                new_verified = 0
            psi_alert = psi >= PSI_THRESHOLD
            accuracy_alert = accuracy < ACCURACY_THRESHOLD
            prior = gate[category]
            gate[category] = _gate_status(category, accuracy, prior, new_since_close, new_since_flood, day)
            if category == RECALL:
                if psi_alert and psi_alert_day is None:
                    psi_alert_day = day
                if accuracy_alert and accuracy_drop_day is None:
                    accuracy_drop_day = day
                if prior == "OPEN" and gate[category] == "CLOSED":
                    close_day = day
                    detection_lag_verified = verified[category] - 120
                if prior == "CLOSED" and gate[category] == "OPEN":
                    reopen_day = day
            row = _simulated({
                "day": day,
                "category": category,
                "psi_value": round(psi, 4),
                "psi_alert": psi_alert,
                "accuracy": accuracy,
                "accuracy_alert": accuracy_alert,
                "accuracy_label": MODELED,
                "gate_status": gate[category],
                "verified_count": verified[category],
                "decision_count": _decision_count(day, category),
                "new_verified_count": new_verified,
                "input_population": "recall_flood" if category == RECALL and day >= 7 else "steady_state",
            })
            series.append(row)
            count = _decision_count(day, category)
            for index in range(count):
                decisions.append(_simulated({
                    "day": day, "category": category, "appointment_id": f"{category}-{day:02d}-{index + 1:03d}",
                    "automation_status": "unverified" if gate[category] == "CLOSED" else "automated",
                    "advisor_reviewed": gate[category] == "CLOSED",
                    "outcome_verified": True,
                    "centroid_updated": gate[category] == "CLOSED",
                    "accuracy": accuracy, "accuracy_label": MODELED,
                }))
    if psi_alert_day is None or accuracy_drop_day is None or close_day is None or reopen_day is None:
        raise RuntimeError("recall scenario did not produce all expected transitions")
    strategy = compare_gate_strategies(series)
    return _simulated({
        "scenario": "CDK-09",
        "categories": list(CATEGORIES),
        "accuracy_threshold": ACCURACY_THRESHOLD,
        "psi_threshold": PSI_THRESHOLD,
        "series": series,
        "decisions": decisions,
        "psi_lead_time_days": accuracy_drop_day - psi_alert_day,
        "detection_lag_verified": detection_lag_verified,
        "psi_alert_day": psi_alert_day,
        "accuracy_drop_day": accuracy_drop_day,
        "gate_close_day": close_day,
        "gate_reopen_day": reopen_day,
        "gate_strategies": strategy,
        "caveat": "MODELED / SIMULATED synthetic regime-break timeline; threshold is configurable",
    })


def compare_gate_strategies(series: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Compare manual, accuracy-only, and dual-signal modeled closure timing."""
    recall = [row for row in series if row["category"] == RECALL]
    first_bad = next(row["day"] for row in recall if row["accuracy"] < ACCURACY_THRESHOLD)
    strategies = [("manual", first_bad + 5, "human notices accuracy degradation"),
                  ("accuracy_only", first_bad + 4, "verification volume reaches accuracy trigger"),
                  ("dual_signal", first_bad + 3, "PSI watch alert accelerates verification; accuracy closes gate")]
    output: list[dict[str, Any]] = []
    for name, close_day, rationale in strategies:
        bad = sum(int(row["decision_count"]) for row in recall if first_bad <= row["day"] < close_day)
        output.append(_simulated({"strategy": name, "close_day": close_day,
                                  "automated_during_degradation": bad, "rationale": rationale,
                                  "psi_alone_closes_gate": False}))
    return output


def render_charts(results: Mapping[str, Any], charts_dir: str | Path) -> list[Path]:
    """Render the four compressed JPEG charts for CDK-09."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    folder = Path(charts_dir)
    folder.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    figure, axis = plt.subplots(figsize=(10, 5))
    days = list(range(1, 23))
    for index, category in enumerate(results["categories"]):
        rows = [row for row in results["series"] if row["category"] == category]
        colors = ["#2b8a3e" if row["gate_status"] == "OPEN" else "#c92a2a" for row in rows]
        axis.scatter(days, [index] * len(days), c=colors, marker="s", s=100)
    axis.set_yticks(range(len(results["categories"])), results["categories"])
    axis.set_xlabel("Day")
    axis.set_ylabel("Category")
    axis.set_title("SIMULATED CDK-09 gate timeline")
    paths.append(folder / "01_gate_timeline.jpg")
    figure.savefig(paths[-1], format="jpg", dpi=120, bbox_inches="tight", pil_kwargs={"quality": 85, "optimize": True})
    plt.close(figure)

    recall = [row for row in results["series"] if row["category"] == RECALL]
    figure, accuracy_axis = plt.subplots(figsize=(10, 5))
    psi_axis = accuracy_axis.twinx()
    accuracy_axis.plot(days, [row["accuracy"] for row in recall], color="#1971c2", marker="o", label="Accuracy (SIMULATED)")
    accuracy_axis.axhline(ACCURACY_THRESHOLD, color="#c92a2a", linestyle="--", label="75% gate threshold")
    psi_axis.plot(days, [row["psi_value"] for row in recall], color="#f08c00", marker="s", label="Factor PSI")
    psi_axis.axhline(PSI_THRESHOLD, color="#862e9c", linestyle=":", label="PSI early-warning threshold")
    accuracy_axis.set_xlabel("Day")
    accuracy_axis.set_ylabel("Rolling accuracy (SIMULATED)")
    psi_axis.set_ylabel("PSI on input factors")
    accuracy_axis.set_title("SIMULATED recall dual-signal overlay")
    lines = accuracy_axis.lines + psi_axis.lines
    accuracy_axis.legend(lines, [line.get_label() for line in lines], loc="center right")
    paths.append(folder / "02_dual_signal_overlay.jpg")
    figure.savefig(paths[-1], format="jpg", dpi=120, bbox_inches="tight", pil_kwargs={"quality": 85, "optimize": True})
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(8, 4))
    strategy = results["gate_strategies"]
    axis.bar([row["strategy"] for row in strategy], [row["automated_during_degradation"] for row in strategy], color=["#c92a2a", "#f08c00", "#1971c2"])
    axis.set_xlabel("Gate-close strategy")
    axis.set_ylabel("Automated decisions during degradation")
    axis.set_title("SIMULATED detection-lag comparison")
    paths.append(folder / "03_detection_lag_comparison.jpg")
    figure.savefig(paths[-1], format="jpg", dpi=120, bbox_inches="tight", pil_kwargs={"quality": 85, "optimize": True})
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(8, 4))
    recovery = [row for row in recall if 11 <= row["day"] <= 22]
    axis.plot([row["day"] for row in recovery], [row["accuracy"] for row in recovery], color="#2b8a3e", marker="o")
    axis.axhline(ACCURACY_THRESHOLD, color="#c92a2a", linestyle="--", label="75% gate threshold")
    axis.set_xlabel("Day")
    axis.set_ylabel("Accuracy (SIMULATED)")
    axis.set_title("SIMULATED recall recovery curve")
    axis.legend()
    paths.append(folder / "04_recovery_curve.jpg")
    figure.savefig(paths[-1], format="jpg", dpi=120, bbox_inches="tight", pil_kwargs={"quality": 85, "optimize": True})
    plt.close(figure)
    return paths


def run(output_dir: str | Path = ARTIFACT_DIR, *, seed: int = 42) -> dict[str, Any]:
    """Run CDK-09 and save its JSON and JPEG artifacts."""
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    results = run_recall_drift(seed=seed)
    results["charts"] = [str(path) for path in render_charts(results, folder / "charts")]
    (folder / "recall_drift_v1.json").write_text(json.dumps(results, indent=2, sort_keys=True), encoding="utf-8")
    return results


simulate_recall_scenario = run_recall_drift


if __name__ == "__main__":
    run()

