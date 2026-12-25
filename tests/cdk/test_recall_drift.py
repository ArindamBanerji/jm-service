from __future__ import annotations

from pathlib import Path

from experiments.cdk.recall_drift import (
    ACCURACY_THRESHOLD,
    CATEGORIES,
    RECALL,
    compare_gate_strategies,
    factor_psi,
    render_charts,
    run_recall_drift,
)


def _recall_rows(result: dict) -> list[dict]:
    return [row for row in result["series"] if row["category"] == RECALL]


def test_steady_state_all_gates_open() -> None:
    result = run_recall_drift()
    assert all(row["gate_status"] == "OPEN" for row in result["series"] if row["day"] <= 6)


def test_psi_spikes_on_recall_flood() -> None:
    result = run_recall_drift()
    assert next(row for row in _recall_rows(result) if row["day"] == 7)["psi_alert"]
    assert next(row for row in _recall_rows(result) if row["day"] == 7)["psi_value"] >= result["psi_threshold"]


def test_other_categories_psi_stable() -> None:
    result = run_recall_drift()
    for category in CATEGORIES:
        if category != RECALL:
            assert max(row["psi_value"] for row in result["series"] if row["category"] == category) < result["psi_threshold"]


def test_accuracy_drops_after_psi() -> None:
    result = run_recall_drift()
    assert result["psi_alert_day"] < result["accuracy_drop_day"]
    assert result["psi_lead_time_days"] > 0


def test_gate_closes_on_accuracy_not_psi() -> None:
    result = run_recall_drift()
    recall = _recall_rows(result)
    assert next(row for row in recall if row["day"] == 7)["gate_status"] == "OPEN"
    assert next(row for row in recall if row["day"] == result["gate_close_day"])["accuracy_alert"]
    assert not next(row for row in recall if row["day"] == 7)["accuracy_alert"]


def test_gate_closes_at_75pct_threshold() -> None:
    result = run_recall_drift()
    closing = next(row for row in _recall_rows(result) if row["day"] == result["gate_close_day"])
    assert closing["accuracy"] < ACCURACY_THRESHOLD
    assert result["gate_close_day"] == 11


def test_other_gates_stay_open() -> None:
    result = run_recall_drift()
    for category in CATEGORIES:
        if category != RECALL:
            assert all(row["gate_status"] == "OPEN" for row in result["series"] if row["category"] == category)


def test_advisor_reviews_during_closure() -> None:
    result = run_recall_drift()
    closure = [row for row in result["decisions"] if row["category"] == RECALL and result["gate_close_day"] <= row["day"] < result["gate_reopen_day"]]
    assert closure
    assert all(row["automation_status"] == "unverified" for row in closure)


def test_recovery_accuracy_climbs() -> None:
    result = run_recall_drift()
    recall = _recall_rows(result)
    assert next(row["accuracy"] for row in recall if row["day"] == 15) == 0.70
    assert next(row["accuracy"] for row in recall if row["day"] == 19) == 0.76
    assert next(row["accuracy"] for row in recall if row["day"] == 22) == 0.78


def test_gate_reopens_after_recovery() -> None:
    result = run_recall_drift()
    reopened = next(row for row in _recall_rows(result) if row["day"] == result["gate_reopen_day"])
    assert reopened["gate_status"] == "OPEN"
    assert reopened["accuracy"] > ACCURACY_THRESHOLD
    assert sum(row["new_verified_count"] for row in _recall_rows(result) if 11 <= row["day"] <= 22) >= 20


def test_detection_lag_is_18_verified_outcomes() -> None:
    result = run_recall_drift()
    assert result["detection_lag_verified"] == 18


def test_dual_signal_fewer_bad_decisions() -> None:
    result = run_recall_drift()
    strategies = {row["strategy"]: row for row in result["gate_strategies"]}
    assert strategies["dual_signal"]["automated_during_degradation"] < strategies["manual"]["automated_during_degradation"]
    assert strategies["dual_signal"]["automated_during_degradation"] < strategies["accuracy_only"]["automated_during_degradation"]
    assert all(not row["psi_alone_closes_gate"] for row in strategies.values())


def test_factor_psi_is_zero_for_identical_inputs() -> None:
    factors = [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]
    assert factor_psi(factors, factors) == 0.0


def test_factor_psi_changes_for_factor_shift() -> None:
    baseline = [[0.1, 0.2] for _ in range(20)]
    current = [[0.9, 0.8] for _ in range(20)]
    assert factor_psi(baseline, current) > 0.25


def test_accuracy_figures_are_simulated() -> None:
    result = run_recall_drift()
    assert all(row["accuracy_label"] == "SIMULATED" for row in result["series"])
    assert result["evidence"] == "SIMULATED"


def test_series_has_every_category_every_day() -> None:
    result = run_recall_drift()
    assert len(result["series"]) == 22 * 6
    assert {(row["day"], row["category"]) for row in result["series"]}.__len__() == 132


def test_strategy_comparison_is_reproducible() -> None:
    result = run_recall_drift()
    assert compare_gate_strategies(result["series"]) == result["gate_strategies"]


def test_charts_render(tmp_path: Path) -> None:
    result = run_recall_drift()
    paths = render_charts(result, tmp_path / "charts")
    assert len(paths) == 4
    assert all(path.suffix == ".jpg" and path.stat().st_size > 0 for path in paths)


def test_empty_factor_psi_is_safe() -> None:
    assert factor_psi([], []) == 0.0


def test_invalid_factor_width_is_rejected() -> None:
    try:
        factor_psi([[0.1, 0.2]], [[0.1]])
    except ValueError as error:
        assert "width" in str(error)
    else:
        raise AssertionError("mismatched factor widths should fail")

