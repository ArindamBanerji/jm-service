from types import SimpleNamespace

from jm_hosted.scoring.jev_measure import measure_jev


def decision(receipt: str, live: str = "a", cold: str = "b") -> SimpleNamespace:
    return SimpleNamespace(receipt_id=receipt, action=live, cold_action=cold)


def observation(receipt: str, verdict: str, resolved: str | None) -> SimpleNamespace:
    return SimpleNamespace(receipt_id=receipt, verdict=verdict, resolved_action=resolved)


def test_empty_space_is_null() -> None:
    result = measure_jev([], [])
    assert result.scored == 0 and result.paired == 0
    assert result.coverage is None and result.delta is None


def test_scored_without_verification_has_zero_coverage() -> None:
    result = measure_jev([decision("1")], [])
    assert result.scored == 1 and result.paired == 0
    assert result.coverage == 0 and result.cold_accuracy is None


def test_mixed_final_verdicts_compare_both_actions() -> None:
    result = measure_jev([decision("1", "a", "b"), decision("2", "b", "b")],
                         [observation("1", "OVERRIDE", "a"), observation("2", "CONFIRM", "b")])
    assert result.paired == 2
    assert result.cold_accuracy == 0.5 and result.learned_accuracy == 1.0
    assert result.delta == 0.5


def test_no_label_is_not_paired() -> None:
    result = measure_jev([decision("1", "a", "a")], [observation("1", "NO_LABEL", None)])
    assert result.paired == 0 and result.coverage == 0


def test_measurement_is_stable_for_repeated_rows() -> None:
    rows = [decision("1", "a", "b")]
    obs = [observation("1", "CONFIRM", "a")]
    assert measure_jev(rows, obs) == measure_jev(rows, obs)
