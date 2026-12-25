"""Thirty-day CDK Expert Panel and capacity-economics simulation."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from pathlib import Path
from random import Random
from typing import Any

from .capacity_economics import compare_baseline_treatment, fleet_rollup, monthly_ledger
from .expert_verification import RISK_TIERS, coverage_warning, uncertainty_first_queue

ARTIFACT_DIR = Path("artifacts/cdk/economics_v1")
ROOFTOPS = ("honda_dallas", "bmw_scottsdale", "rural_chevy", "ford_midsize", "new_toyota")


def _modeled(values: dict[str, Any]) -> dict[str, Any]:
    values["evidence"] = "MODELED"
    values["label"] = "MODELED"
    return values


def _appointment(rooftop: str, day: int, index: int, rng: Random) -> dict[str, Any]:
    tier = RISK_TIERS[(index + day) % len(RISK_TIERS)]
    uncertainty = round(0.10 + rng.random() * 0.89, 4)
    treatment = day >= 30
    risk = tier in {"at_risk", "likely_no_show"}
    show_probability = {"will_show": 0.91, "at_risk": 0.69, "likely_no_show": 0.43}[tier]
    if treatment and risk:
        show_probability += 0.13
    showed = rng.random() < show_probability
    return {
        "rooftop_id": rooftop,
        "date": (date(2027, 1, 1) + timedelta(days=day)).isoformat(),
        "appointment_id": f"{rooftop}-{day + 1:02d}-{index + 1:03d}",
        "prediction": tier,
        "intervention": "advisor_outreach" if treatment and risk else "none",
        "actual_outcome": "show" if showed else "no_show",
        "actual_tier": "will_show" if showed else "likely_no_show",
        "uncertainty": uncertainty,
    }


def _simulate_window(rooftops: tuple[str, ...], days: int, seed: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = Random(seed)
    outcomes: list[dict[str, Any]] = []
    daily: list[dict[str, Any]] = []
    for rooftop in rooftops:
        for day in range(days):
            scored_count = 30 + rng.randrange(21)
            rows = [_appointment(rooftop, day, index, rng) for index in range(scored_count)]
            queue = uncertainty_first_queue(rows, 10)
            for row in rows:
                row["advisor_verified"] = row in queue
                row["verified"] = True
                outcomes.append(row)
            tier_accuracy = {}
            for tier in RISK_TIERS:
                tier_rows = [row for row in rows if row["prediction"] == tier]
                correct = sum(row["prediction"] == row["actual_tier"] for row in tier_rows)
                tier_accuracy[tier] = correct / len(tier_rows) if tier_rows else None
            daily.append(_modeled({
                "rooftop_id": rooftop, "day": day + 1, "scored": scored_count,
                "advisor_verified": len(queue), "batch_verified": scored_count,
                "advisor_coverage": len(queue) / scored_count,
                "batch_coverage": 1.0,
                "coverage_warning": coverage_warning(scored_count, len(queue)),
                "accuracy_by_tier": tier_accuracy,
                "gate_status": {tier: "OPEN" for tier in RISK_TIERS},
            }))
    return outcomes, daily


def simulate_30_days(
    rooftop_ids: Iterable[str] = ROOFTOPS, *, seed: int = 42,
) -> dict[str, Any]:
    """Run the requested 30-day advisor verification workflow.

    Each day scores 30–50 appointments, reviews the ten most uncertain, and
    records every end-of-day ground-truth outcome.
    """
    rooftops = tuple(rooftop_ids)
    if not rooftops or len(set(rooftops)) != len(rooftops):
        raise ValueError("rooftop_ids must be non-empty and distinct")
    outcomes, daily = _simulate_window(rooftops, 30, seed)
    ledgers = {
        rooftop: monthly_ledger(rooftop, "2027-02", [row for row in outcomes if row["rooftop_id"] == rooftop])
        for rooftop in rooftops
    }
    return _modeled({
        "simulation_days": 30,
        "rooftops": list(rooftops),
        "outcomes": outcomes,
        "daily": daily,
        "ledgers": ledgers,
        "fleet": fleet_rollup(ledgers),
        "baseline_treatment": compare_baseline_treatment(outcomes),
    })


def _save_jpeg(path: Path, figure: Any) -> None:
    figure.savefig(path, format="jpg", dpi=120, bbox_inches="tight", pil_kwargs={"quality": 85, "optimize": True})
    figure.clear()


def render_charts(results: Mapping[str, Any], charts_dir: str | Path) -> list[Path]:
    """Render the five compressed JPEG charts required by the demo."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    folder = Path(charts_dir)
    folder.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    ledger = next(iter(results["ledgers"].values()))
    summary = ledger["summary"]
    figure, axis = plt.subplots(figsize=(8, 4))
    labels = ["Recovered revenue", "JM cost", "Net impact"]
    values = [summary["recovered_revenue"], -summary["jm_cost"], summary["net_impact"]]
    axis.bar(labels, values, color=["#2b8a3e", "#c92a2a", "#1971c2"])
    axis.set_title("MODELED monthly ledger attribution")
    axis.set_ylabel("Dollars")
    paths.append(folder / "01_monthly_ledger_waterfall.jpg")
    _save_jpeg(paths[-1], figure)
    plt.close(figure)

    ranking = list(results.get("fleet_24", results["fleet"])["rooftop_ranking"])
    figure, axis = plt.subplots(figsize=(9, 5))
    axis.barh([str(row["rooftop_id"]) for row in ranking], [row["net_impact"] for row in ranking], color="#1971c2")
    axis.invert_yaxis()
    axis.set_title("MODELED fleet net impact by rooftop")
    axis.set_xlabel("Net impact ($)")
    paths.append(folder / "02_fleet_roi_comparison.jpg")
    _save_jpeg(paths[-1], figure)
    plt.close(figure)

    comparison = results["baseline_treatment"]
    figure, axis = plt.subplots(figsize=(8, 4))
    stores = [str(row["rooftop_id"]) for row in comparison["per_rooftop"]]
    x = range(len(stores))
    width = 0.38
    axis.bar([value - width / 2 for value in x], [row["baseline_show_rate"] or 0 for row in comparison["per_rooftop"]], width, label="Baseline")
    axis.bar([value + width / 2 for value in x], [row["treatment_show_rate"] or 0 for row in comparison["per_rooftop"]], width, label="Treatment")
    axis.set_xticks(list(x), stores, rotation=25, ha="right")
    axis.set_ylim(0, 1)
    axis.set_title("MODELED before/after show rate")
    axis.legend()
    paths.append(folder / "03_before_after_show_rate.jpg")
    _save_jpeg(paths[-1], figure)
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(8, 4))
    days = list(range(1, 31))
    coverage = [sum(row["advisor_coverage"] for row in results["daily"] if row["day"] == day) / len(results["rooftops"]) for day in days]
    axis.plot(days, coverage, color="#f08c00")
    axis.axhline(0.05, color="#c92a2a", linestyle="--", label="5% warning threshold")
    axis.set_ylim(0, 1)
    axis.set_title("MODELED Expert Panel advisor coverage")
    axis.set_xlabel("Day")
    axis.set_ylabel("Top-10 verified / scored")
    axis.legend()
    paths.append(folder / "04_expert_verification_coverage.jpg")
    _save_jpeg(paths[-1], figure)
    plt.close(figure)

    figure, axis = plt.subplots(figsize=(8, 4))
    tier_values = []
    for tier in RISK_TIERS:
        treatment_daily = results.get("treatment_daily", results["daily"])
        values = [row["accuracy_by_tier"].get(tier) for row in treatment_daily if row["day"] > 30 and row["accuracy_by_tier"].get(tier) is not None]
        tier_values.append(sum(values) / len(values) if values else 0)
    axis.bar(RISK_TIERS, tier_values, color="#2b8a3e")
    axis.set_ylim(0, 1)
    axis.set_title("MODELED accuracy by risk tier after 30 treatment days")
    axis.set_ylabel("Accuracy")
    paths.append(folder / "05_accuracy_by_risk_tier.jpg")
    _save_jpeg(paths[-1], figure)
    plt.close(figure)
    return paths


def run(output_dir: str | Path = ARTIFACT_DIR, *, seed: int = 42) -> dict[str, Any]:
    """Run the simulation and write JSON plus five JPEG artifacts."""
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    results = simulate_30_days(seed=seed)
    economics_outcomes, treatment_daily = _simulate_window(tuple(results["rooftops"]), 60, seed)
    results["treatment_daily"] = treatment_daily
    results["economics_outcomes"] = economics_outcomes
    results["economics_days"] = 60
    results["baseline_treatment"] = compare_baseline_treatment(economics_outcomes)
    results["ledgers"] = {
        rooftop: monthly_ledger(rooftop, "2027-02", [row for row in economics_outcomes if row["rooftop_id"] == rooftop])
        for rooftop in results["rooftops"]
    }
    results["fleet"] = fleet_rollup(results["ledgers"])
    # A 24-rooftop fleet ranking is used for the comparison chart while the
    # workflow itself remains the requested five-rooftop simulation.
    fleet_ledgers: dict[str, Any] = dict(results["ledgers"])
    for index in range(19):
        rooftop = f"modeled_rooftop_{index + 6:02d}"
        rows = [dict(row, rooftop_id=rooftop) for row in results["outcomes"][index * 3:(index + 1) * 3]]
        fleet_ledgers[rooftop] = monthly_ledger(rooftop, "2027-02", rows)
    results["fleet_24"] = fleet_rollup(fleet_ledgers)
    results["charts"] = [str(path) for path in render_charts(results, folder / "charts")]
    (folder / "economics_v1.json").write_text(json.dumps(results, indent=2, sort_keys=True), encoding="utf-8")
    return results


if __name__ == "__main__":
    run()

