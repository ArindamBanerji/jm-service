from __future__ import annotations

from experiments.cdk.modality_check import detect_modality, run_modality_check


def test_modality_detection_runs() -> None:
    result = run_modality_check()
    assert set(result["categories"]) == {"maintenance", "repair", "recall", "warranty", "diagnostic", "tire_service"}


def test_recall_becomes_bimodal_during_flood() -> None:
    result = run_modality_check()
    recall = result["categories"]["recall"]
    assert recall["steady_state"]["modality"] == "unimodal"
    assert recall["recall_flood"]["modality"] == "bimodal"
    assert recall["recall_flood"]["prototype_count"] == 2


def test_other_categories_remain_unimodal() -> None:
    result = run_modality_check()
    for name, row in result["categories"].items():
        if name != "recall":
            assert row["steady_state"]["modality"] == "unimodal"
            assert row["recall_flood"]["modality"] == "unimodal"


def test_modality_outputs_are_simulated() -> None:
    result = run_modality_check()
    assert result["evidence"] == "SIMULATED"
    assert all(row["evidence"] == "SIMULATED" for row in result["categories"].values())


def test_insufficient_modality_data_is_explicit() -> None:
    result = detect_modality([[0.5, 0.5]] * 4, category="recall")
    assert result["modality"] == "insufficient_data"
    assert result["prototype_count"] == 1


def test_modality_rejects_mismatched_rows() -> None:
    try:
        detect_modality([[0.1, 0.2], [0.3]], category="recall")
    except ValueError as error:
        assert "width" in str(error)
    else:
        raise AssertionError("mismatched rows should fail")

