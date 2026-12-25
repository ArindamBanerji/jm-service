from __future__ import annotations

from experiments.cdk.capacity_economics import (
    JM_COST_PER_SCORE,
    attribute_dollar_impact,
    compare_baseline_treatment,
    fleet_rollup,
    monthly_ledger,
)


def outcomes() -> list[dict[str, object]]:
    return [
        {"date": "2027-02-01", "appointment_id": "A-1", "prediction": "at_risk", "intervention": "advisor_outreach", "actual_outcome": "show", "rooftop_id": "north"},
        {"date": "2027-02-02", "appointment_id": "A-2", "prediction": "likely_no_show", "intervention": "advisor_outreach", "actual_outcome": "show", "rooftop_id": "north"},
        {"date": "2027-02-03", "appointment_id": "A-3", "prediction": "will_show", "intervention": "none", "actual_outcome": "show", "rooftop_id": "north"},
        {"date": "2027-02-04", "appointment_id": "A-4", "prediction": "at_risk", "intervention": "none", "actual_outcome": "show", "rooftop_id": "north"},
        {"date": "2027-02-05", "appointment_id": "A-5", "prediction": "at_risk", "intervention": "advisor_outreach", "actual_outcome": "no_show", "rooftop_id": "north"},
    ]


def test_cdk_dollar_attribution_basic() -> None:
    result = attribute_dollar_impact(outcomes(), avg_ro_value=400)
    assert result["count_recovered"] == 2
    assert result["recovered_revenue"] == 800.0


def test_jm_cost_calculation() -> None:
    result = attribute_dollar_impact(outcomes())
    assert result["total_scored"] == 5
    assert result["jm_cost"] == 5 * JM_COST_PER_SCORE


def test_roi_positive_and_uses_cost_denominator() -> None:
    result = attribute_dollar_impact(outcomes())
    assert result["roi"] == 800 / 0.1
    assert result["roi"] > 1


def test_only_risk_with_intervention_and_show_is_recovered() -> None:
    result = attribute_dollar_impact(outcomes())
    assert result["count_recovered"] == 2
    assert result["count_recovered"] != 3


def test_monthly_ledger_columns_and_traceability() -> None:
    ledger = monthly_ledger("north", "2027-02", outcomes())
    assert ledger["columns"] == ["date", "appointment_id", "prediction", "intervention", "actual_outcome", "attributed_revenue", "jm_cost"]
    assert {row["appointment_id"] for row in ledger["rows"]} == {f"A-{index}" for index in range(1, 6)}


def test_monthly_ledger_summary_matches_rows() -> None:
    ledger = monthly_ledger("north", "2027-02", outcomes())
    assert ledger["summary"]["total_recovered"] == 2
    assert sum(row["attributed_revenue"] for row in ledger["rows"]) == 800.0
    assert sum(row["jm_cost"] for row in ledger["rows"]) == 0.1
    assert ledger["summary"]["net_impact"] == 799.9


def test_fleet_rollup_aggregation() -> None:
    north = monthly_ledger("north", "2027-02", outcomes())
    south = monthly_ledger("south", "2027-02", outcomes()[:1])
    result = fleet_rollup({"north": north, "south": south})
    assert result["total_recovered"] == 3
    assert result["total_cost"] == 0.12
    assert result["rooftop_ranking"][0]["rooftop_id"] == "north"


def test_quarterly_projection_is_three_times_monthly_actuals() -> None:
    result = fleet_rollup([monthly_ledger("north", "2027-02", outcomes())])
    projection = result["quarterly_projection"]
    assert projection["recovered_revenue"] == 2400.0
    assert projection["net_impact"] == 2399.7


def test_baseline_vs_treatment() -> None:
    rows = []
    for day in range(60):
        rows.append({"date": f"2027-01-{day + 1:02d}" if day < 30 else f"2027-02-{day - 29:02d}", "rooftop_id": "north", "actual_outcome": "no_show" if day < 10 else "show"})
    result = compare_baseline_treatment(rows)
    assert result["baseline_show_rate"] < result["treatment_show_rate"]
    assert result["comparison_type"] == "before_after_not_randomized"


def test_modeled_labels_on_all_economics_outputs() -> None:
    ledger = monthly_ledger("north", "2027-02", outcomes())
    rollup = fleet_rollup([ledger])
    assert ledger["evidence"] == ledger["summary"]["evidence"] == "MODELED"
    assert all(row["evidence"] == "MODELED" for row in ledger["rows"])
    assert rollup["quarterly_projection"]["evidence"] == "MODELED"


def test_empty_economics_is_safe() -> None:
    result = attribute_dollar_impact([])
    assert result["jm_cost"] == 0.0
    assert result["roi"] == 0.0
    assert monthly_ledger("empty", "2027-02", [])["rows"] == []


def test_generator_outcomes_are_supported() -> None:
    ledger = monthly_ledger("north", "2027-02", (row for row in outcomes()))
    assert len(ledger["rows"]) == 5
    assert ledger["summary"]["total_recovered"] == 2


def test_negative_average_ro_value_is_rejected() -> None:
    try:
        attribute_dollar_impact(outcomes(), avg_ro_value=-1)
    except ValueError as error:
        assert "non-negative" in str(error)
    else:
        raise AssertionError("negative revenue should be rejected")

