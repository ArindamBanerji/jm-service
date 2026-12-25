from __future__ import annotations

from pathlib import Path

from experiments.cdk.expert_simulation import render_charts, simulate_30_days
from experiments.cdk.expert_verification import (
    ETA_CONFIRM,
    ETA_OVERRIDE,
    RISK_TIERS,
    apply_verification_eta,
    configure_expert_panel,
    coverage_warning,
    simulate_advisor_workflow,
    uncertainty_first_queue,
    verification_eta,
)


def _appointments(count: int = 12) -> list[dict[str, object]]:
    return [{"appointment_id": f"A-{index}", "uncertainty": index / 20, "prediction": "at_risk", "actual_tier": "at_risk"} for index in range(count)]


def test_expert_panel_configuration_matches_eb_defaults() -> None:
    config = configure_expert_panel()
    assert config["queue_order"] == "uncertainty_descending"
    assert config["coverage_warning_threshold"] == 0.05
    assert config["verification_actions"]["endorse"]["eta"] == ETA_CONFIRM
    assert config["verification_actions"]["override"]["eta"] == ETA_OVERRIDE


def test_expert_queue_uncertainty_order() -> None:
    queue = uncertainty_first_queue(_appointments(), limit=10)
    assert [row["appointment_id"] for row in queue] == [f"A-{index}" for index in range(11, 1, -1)]


def test_coverage_warning_at_5pct() -> None:
    assert coverage_warning(42, 2)
    assert not coverage_warning(42, 3)


def test_endorse_eta() -> None:
    assert verification_eta("endorse") == 0.05
    assert apply_verification_eta(0.5, 1.0, "endorse") == 0.525


def test_override_eta() -> None:
    assert verification_eta("override") == 0.01
    assert apply_verification_eta(0.5, 0.0, "override") == 0.495


def test_batch_verification_workflow() -> None:
    result = simulate_advisor_workflow()
    assert result["scored_count"] == 42
    assert result["queue_size"] == 10
    assert result["endorse_count"] == 7
    assert result["override_count"] == 3
    assert result["batch_verified_count"] == 42
    assert all(row["ground_truth_recorded"] for row in result["batch_verifications"])


def test_accuracy_by_tier_computed() -> None:
    result = simulate_advisor_workflow()
    assert set(result["accuracy_by_tier"]) == set(RISK_TIERS)
    assert all(result["accuracy_by_tier"][tier]["scored"] > 0 for tier in RISK_TIERS)


def test_gate_update_after_verification() -> None:
    result = simulate_advisor_workflow()
    assert all(row["status"] == "OPEN" for row in result["gate_status"].values())
    assert all(row["verified"] >= row["verification_floor"] for row in result["gate_status"].values())


def test_modeled_expert_outputs_are_labeled() -> None:
    result = simulate_advisor_workflow()
    assert result["evidence"] == "MODELED"
    assert result["policy"]["evidence"] == "MODELED"
    assert all(row["evidence"] == "MODELED" for row in result["advisor_verifications"])


def test_30day_simulation_completes_for_five_rooftops() -> None:
    result = simulate_30_days()
    assert result["simulation_days"] == 30
    assert len(result["rooftops"]) == 5
    assert len(result["daily"]) == 150
    assert all(row["batch_coverage"] == 1.0 for row in result["daily"])


def test_simulation_tracks_gate_transitions_and_coverage() -> None:
    result = simulate_30_days(seed=7)
    assert all("gate_status" in row and set(row["gate_status"]) == set(RISK_TIERS) for row in result["daily"])
    assert all(0 < row["advisor_coverage"] < 1 for row in result["daily"])


def test_charts_render(tmp_path: Path) -> None:
    result = simulate_30_days()
    result["fleet_24"] = result["fleet"]
    paths = render_charts(result, tmp_path / "charts")
    assert len(paths) == 5
    assert all(path.suffix == ".jpg" and path.stat().st_size > 0 for path in paths)


def test_queue_limit_must_be_positive() -> None:
    try:
        uncertainty_first_queue(_appointments(), 0)
    except ValueError as error:
        assert "positive" in str(error)
    else:
        raise AssertionError("zero queue limit should be rejected")

