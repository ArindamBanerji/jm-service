"""D02 proof groups for acquisition, diagnosis and recall."""

from __future__ import annotations

from pathlib import Path

from experiments.cdk.fixed_ops.acquisition import run as run_acquisition
from experiments.cdk.fixed_ops.diagnosis import run as run_diagnosis
from experiments.cdk.fixed_ops.recall import run as run_recall
from experiments.cdk.fixed_ops.contracts import CATEGORIES, FACTORS, ScenarioResult


ROOT = Path(__file__).resolve().parents[2] / "experiments/cdk/data"


def test_donor_isolation_and_equal_weight_aggregation() -> None:
    payload = run_acquisition(42, ROOT)
    result = ScenarioResult.model_validate(payload["result"])
    assert result.scenario == "CDK-06"
    assert result.measured is not None
    assert result.measured["donor_count"].value == 24
    assert result.measured["donor_support"].value
    assert result.prior_hash != result.measured["cold_prior_support"].value


def test_acquisition_checkpoints_and_first_gate_are_paired() -> None:
    payload = run_acquisition(42, ROOT)
    ramp = payload["ramp"]
    assert [row["decisions"] for row in ramp] == [1, 10, 20, 50, 100, 200, 350]
    assert all(
        {"decisions", "cold", "seeded", "cold_verified_total", "seeded_verified_total"}
        <= set(row)
        for row in ramp
    )
    assert all(row["cold"]["scope"]["kind"] == "attendance" for row in ramp)


def test_diagnosis_has_equal_plateau_and_distinct_leaders() -> None:
    payload = run_diagnosis(42, ROOT)
    stores = payload["stores"]
    assert [(row["bookings"], row["no_shows"]) for row in stores] == [
        (350, 49),
        (350, 49),
    ]
    assert {row["top_factor"] for row in stores} == {
        "appointment_lead_time",
        "confirmation_status",
    }
    assert all(len(row["factor_importance"]) == 6 for row in stores)


def test_factor_order_and_recommendation_axes_are_canonical() -> None:
    payload = run_diagnosis(42, ROOT)
    measured = payload["result"]["measured"]
    assert measured is not None
    assert measured["canonical_factor_order"]["value"] == list(FACTORS["attendance"])
    assert tuple(FACTORS["attendance"]) == (
        "prior_show_rate",
        "confirmation_status",
        "days_since_last_visit",
        "appointment_lead_time",
        "time_slot_risk",
        "service_value",
    )


def test_recall_shock_is_selective_and_has_detection_delay() -> None:
    payload = run_recall(42, ROOT)
    tracks = payload["tracks"]
    assert len(payload["timeline"]) == 4
    assert tracks["recall"][10]["state"] == "CLOSED"
    assert tracks["recall"][10]["day"] == 11
    for category in CATEGORIES:
        if category != "recall":
            assert all(point["state"] == "OPEN" for point in tracks[category])


def test_recall_reopens_after_support_and_has_zero_automation_while_closed() -> None:
    payload = run_recall(42, ROOT)
    recall = payload["tracks"]["recall"]
    assert recall[20]["state"] == "CLOSED"
    assert recall[21]["state"] == "OPEN"
    assert payload["result"]["catalog"]["closure_automation"]["value"] == 0
