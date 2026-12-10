"""Accounting, matched valuation, and mature outreach evidence in C25."""

import json
from pathlib import Path
from statistics import pstdev

import pytest

from experiments.cdk.business import ARMS, simulate, summarize
from experiments.cdk.inventory import Inventory

ROOT = Path(__file__).resolve().parents[2] / "fixtures/cdk"


@pytest.fixture(scope="module")
def results():
    schema = json.loads((ROOT / "schema.json").read_bytes())
    data = {}
    for number in (2, 3, 7):
        fixture = json.loads((ROOT / f"honda_dallas/EX-{number}.json").read_bytes())
        data[number] = (
            fixture,
            simulate(fixture, schema["surfaces"][fixture["surface"]], 21),
        )
    return data


def test_inventory_ledger_aging_arrivals_and_conservation():
    book = Inventory(["idle", "busy"])
    book.advance(0)
    book.order_and_issue("busy", "increase_stock", 13, 2)
    book.advance(1)
    assert book.daily[0]["stockout_day"] == 1
    assert book.items["busy"].in_transit == 6
    book.advance(2)
    assert (book.items["busy"].on_hand, book.items["busy"].in_transit) == (6, 0)
    book.advance(90)
    book.close_day()
    assert book.daily[88]["dead_units"] == 0
    assert book.daily[89]["dead_units"] == 12
    assert book.daily[90]["dead_units"] == 18
    for day in book.daily:
        assert (
            day["dead_units"] + day["active_units"] + day["in_transit"]
            == day["total_units"]
        )
        assert day["total_units"] == 24 + 6 - 12


def test_dead_stock_reduction_and_fill_are_measured_on_same_demands(results):
    fixture, replay = results[2]
    active = {
        row["category"]
        for row in fixture["cases"]
        if row["occurrence_time"] >= "2026-10-17"
    }
    assert active == set(fixture["categories"])
    a, b = [replay["arms"][name] for name in ARMS]
    assert len(a["daily"]) == len(b["daily"]) == 90
    assert [d["demand"] for d in a["daily"]] == [d["demand"] for d in b["daily"]]
    for arm in (a, b):
        kpi = arm["kpis"]
        assert (
            kpi["dead_stock_usd"] == 0
        )  # Every tracked category had demand; strict reduction impossible.
        assert (
            kpi["fill_rate"] == sum(d["filled"] for d in arm["daily"]) / kpi["demand"]
        )
        assert kpi["stockout_days"] == sum(
            d["filled"] < d["demand"] for d in arm["daily"]
        )


def test_dispersion_compares_three_appraisers_on_same_vehicle(results):
    fixture, replay = results[3]
    by_vehicle: dict[str, list[float]] = {}
    for case in fixture["cases"]:
        by_vehicle.setdefault(case["matched_vehicle_id"], []).append(
            case["evaluation"]["outcome_by_action"]["middle_band"]["appraisal_value"]
        )
    spreads = [pstdev(v) for v in by_vehicle.values() if len(v) == 3]
    assert replay["arms"]["control"]["kpis"]["matched_vehicles"] == len(spreads)
    assert replay["arms"]["control"]["kpis"]["dispersion_usd"] == max(spreads) == 0
    assert replay["arms"]["learning"]["kpis"]["dispersion_usd"] >= 0
    sample = [
        dict(vehicle="v", appraiser=i, midpoint=v, error=0, days=1)
        for i, v in enumerate([90, 100, 110])
    ]
    assert summarize(3, sample, [], [])["dispersion_usd"] == pstdev([90, 100, 110])


def test_valuation_error_and_censor_denominators(results):
    fixture, replay = results[3]
    control = replay["arms"]["control"]["kpis"]
    realized = [
        c["evaluation"]["outcome_by_action"]["middle_band"] for c in fixture["cases"]
    ]
    sold = [r for r in realized if not r["unsold"]]
    assert 0 < len(sold) < len(realized)
    assert control["mean_days"] == sum(
        90 if r["unsold"] else r["days_to_sale"] for r in realized
    ) / len(realized)
    assert control["mean_error_usd"] == pytest.approx(
        sum(abs(r["net_sale_value"] - r["appraisal_value"]) for r in sold) / len(sold)
    )
    assert (
        replay["arms"]["learning"]["kpis"]["mean_error_usd"]
        < 2 * control["mean_error_usd"]
    )


def test_channel_specific_booking_and_completion(results):
    fixture, replay = results[7]
    for arm in ARMS:
        counts = replay["arms"][arm]["kpis"]
        groups = [counts[c] for c in fixture["actions"]]
        for key in ("contacted", "booked", "completed"):
            assert sum(g[key] for g in groups) == counts["all"][key]
        assert counts["all"]["contacted"] == len(fixture["cases"])
        for g in groups:
            n = g["contacted"]
            assert g["booking_rate"] == (g["booked"] / n if n else None)
            assert g["completion_rate"] == (g["completed"] / n if n else None)
        assert counts["all"]["completed"] < counts["all"]["booked"]


def test_completion_never_exceeds_booking_at_any_checkpoint(results):
    _, replay = results[7]
    for point in replay["checkpoints"]:
        for arm in ARMS:
            counts = point["after_followup"][arm]
            assert counts["all"]["contacted"] == point["issued"]
            for group in counts.values():
                assert 0 <= group["completed"] <= group["booked"] <= group["contacted"]
    assert replay["arms"]["control"]["updates"] == 0


def test_early_recall_scores_cannot_learn_from_future_completions(results):
    from datetime import datetime, timedelta

    fixture, _ = results[7]
    schema = json.loads((ROOT / "schema.json").read_bytes())["surfaces"]["recall"]
    cases = sorted(fixture["cases"], key=lambda c: c["occurrence_time"])[:60]
    for i, case in enumerate(cases):
        case = dict(case)
        start = datetime.fromisoformat("2026-01-15T00:00:00+00:00") + timedelta(
            minutes=i
        )
        case.update(
            occurrence_time=start.isoformat(),
            maturity_time=(start + timedelta(days=60)).isoformat(),
            category="airbag",
            allowed_actions=list(schema["actions"]),
            evidence=dict(missing=True, cancelled=False),
        )
        case["evaluation"] = dict(
            correct_action=schema["actions"][-1],
            outcome_by_action={
                a: dict(booked=True, remedy_completed_60d=True)
                for a in schema["actions"]
            },
        )
        cases[i] = case
    replay = simulate({**fixture, "cases": cases}, schema, 21)
    for point in replay["checkpoints"]:
        assert point["updates"] == 0
        assert point["gates"]["0"]["airbag"]["verified"] == 0
    arm = replay["arms"]["learning"]
    assert arm["updates"] == 0
    assert arm["unsupported_labels"] == arm["unresolved"] == 60
    assert arm["kpis"]["all"]["completed"] == 60
