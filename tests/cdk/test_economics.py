"""Proof groups for the CDK-10 decision-level economics ledger."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.cdk.economics.experiment import run, write_result
from experiments.cdk.economics.ledger import (
    AttributionMethod,
    attribute_decision,
    zero_dollar_week,
)


@pytest.fixture(scope="module")
def result() -> dict[str, Any]:
    return run()


@pytest.fixture(scope="module")
def month(result: dict[str, Any]) -> dict[str, Any]:
    return result["months"][0]


def test_holdout_and_scored_reconcile_to_total(month: dict[str, Any]) -> None:
    summary = month["summary"]
    assert summary["total_appointments"] == 1240
    assert summary["holdout_count"] == 124
    assert summary["scored_count"] == 1116
    assert summary["holdout_count"] + summary["scored_count"] == summary["total_appointments"]
    assert len(month["rows"]) == summary["total_appointments"]


def test_attribution_methods_produce_expected_values() -> None:
    backfill = attribute_decision(
        decision_date="2026-12-03", receipt_id="R-4217", category="maintenance",
        action="hold_backfill", outcome="no_show", ro_number="#89231",
        backfill_ro_value_dollars=387.0,
    )
    extra_confirm = attribute_decision(
        decision_date="2026-12-03", receipt_id="R-4218", category="repair",
        action="extra_confirm", outcome="show", ro_number="#89234", ro_value_dollars=275.0,
    )
    slot = attribute_decision(
        decision_date="2026-12-04", receipt_id="R-4225", category="maintenance",
        action="offer_better_slot", outcome="show", ro_number="#89247",
        ro_value_dollars=275.0, baseline_show_probability=0.65, moved_to_better_slot=True,
    )
    cost = attribute_decision(
        decision_date="2026-12-04", receipt_id="R-4226", category="recall",
        action="flag_advisor", outcome="no_show", ro_number=None,
    )
    assert (backfill.attributed_dollars, backfill.method) == (387.0, AttributionMethod.BACKFILL_FILLED)
    assert (extra_confirm.attributed_dollars, extra_confirm.method) == (0.0, AttributionMethod.MIGHT_HAVE_SHOWN)
    assert (slot.attributed_dollars, slot.method) == (96.25, AttributionMethod.SLOT_IMPROVEMENT)
    assert (cost.attributed_dollars, cost.scoring_cost_dollars) == (0.0, 0.02)
    assert cost.method == AttributionMethod.SCORING_COST


def test_closed_gate_is_a_zero_dollar_week() -> None:
    row = attribute_decision(
        decision_date="2027-01-15", receipt_id="R-1", category="tire_service",
        action="offer_better_slot", outcome="show", ro_number="#1",
        ro_value_dollars=300.0, baseline_show_probability=0.5,
        moved_to_better_slot=True, gate_state="CLOSED", week="2027-01-W3",
    )
    closed = zero_dollar_week([row], week="2027-01-W3", gate_state="CLOSED")
    assert closed[0].attributed_dollars == 0.0
    assert closed[0].scoring_cost_dollars == 0.0
    assert closed[0].method == AttributionMethod.GATE_CLOSED
    assert closed[0].gate_state == "CLOSED"


def test_monthly_net_subtracts_scoring_cost_once(month: dict[str, Any]) -> None:
    summary = month["summary"]
    assert summary["scoring_cost_dollars"] == pytest.approx(1116 * 0.02)
    assert summary["net_attributed_dollars"] == pytest.approx(
        summary["gross_attributed_dollars"] - summary["scoring_cost_dollars"]
    )
    assert summary["gross_attributed_dollars"] > summary["net_attributed_dollars"]


def test_receipt_gross_rows_sum_to_monthly_gross(month: dict[str, Any]) -> None:
    assert sum(row["attributed_dollars"] for row in month["rows"]) == pytest.approx(
        month["summary"]["gross_attributed_dollars"]
    )
    assert sum(row["scoring_cost_dollars"] for row in month["rows"]) == pytest.approx(
        month["summary"]["scoring_cost_dollars"]
    )


def test_ro_numbers_and_receipts_are_unique_for_scored_rows(month: dict[str, Any]) -> None:
    scored = [row for row in month["rows"] if not row["is_holdout"]]
    receipts = [row["receipt_id"] for row in scored]
    ros = [row["ro_number"] for row in scored if row["ro_number"] is not None]
    assert len(receipts) == len(set(receipts)) == 1116
    assert len(ros) == len(set(ros))


def test_holdout_baseline_and_scored_delta_are_explicit(month: dict[str, Any]) -> None:
    summary = month["summary"]
    assert 0.0 <= summary["holdout_no_show_rate"] <= 1.0
    assert 0.0 <= summary["scored_no_show_rate"] <= 1.0
    assert summary["no_show_delta"] == pytest.approx(
        summary["holdout_no_show_rate"] - summary["scored_no_show_rate"]
    )
    assert summary["baseline_method"] == "10% holdout no-show rate"
    assert summary["evidence"] == "MODELED"


def test_three_month_trend_is_reproducible_and_modeled(result: dict[str, Any], tmp_path: Path) -> None:
    assert [month["month"] for month in result["months"]] == ["2026-12", "2027-01", "2027-02"]
    net = [month["summary"]["net_attributed_dollars"] for month in result["months"]]
    assert all(value > 0 for value in net)
    assert net[0] < net[1] < net[2]
    assert all(month["summary"]["evidence"] == "MODELED" for month in result["months"])
    output = write_result(result, tmp_path)
    assert json.loads(output.read_text(encoding="utf-8"))["scenario"] == "CDK-10"


def test_zero_week_is_present_in_every_month(result: dict[str, Any]) -> None:
    for month in result["months"]:
        week = month["zero_dollar_week"]
        assert week["gate_state"] == "CLOSED"
        assert week["gross_attributed_dollars"] == 0.0
        assert week["scoring_cost_dollars"] == 0.0
        assert week["net_attributed_dollars"] == 0.0
        assert week["evidence"] == "MODELED"


def test_receipt_schema_contains_decision_trace(month: dict[str, Any]) -> None:
    row = next(row for row in month["rows"] if not row["is_holdout"])
    assert set(("date", "receipt_id", "category", "action", "outcome", "ro_number",
                "attributed_dollars", "method")).issubset(row)
    assert row["receipt_id"].startswith("R-")
