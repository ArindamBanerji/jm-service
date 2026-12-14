"""Proofs for CDK-09 category-local drift detection."""

from __future__ import annotations

from experiments.cdk.drift.engine import DriftEngine
from experiments.cdk.drift.experiment import CATEGORIES, run


def test_recall_closes_after_regime_break() -> None:
    result = run(21)
    closed = [t for t in result["transitions"] if t["state"] == "CLOSED"]
    assert closed == [
        {
            "category": "recall",
            "state": "CLOSED",
            "decision_index": 217,
            "accuracy": 0.1,
            "reason": "below_threshold",
        }
    ]


def test_other_five_categories_stay_open() -> None:
    result = run(42)
    assert all(not transitions for transitions in result["other_categories"].values())


def test_recall_reopens_after_recovery_support() -> None:
    transitions = run(73)["transitions"]
    assert transitions[-1]["state"] == "OPEN"
    assert transitions[-1]["decision_index"] == 259
    assert transitions[-1]["reason"] == "recovery_support"


def test_transition_log_has_category_accuracy_and_reason() -> None:
    transitions = run(21)["transitions"]
    assert [item["category"] for item in transitions] == ["recall", "recall"]
    assert all(0 <= item["accuracy"] <= 1 for item in transitions)
    assert [item["decision_index"] for item in transitions] == [217, 259]


def test_sliding_window_matches_manual_computation() -> None:
    engine = DriftEngine(window=4, reopen_minimum=2)
    engine.prime("recall", [True] * 4)
    for index, correct in enumerate((False, False), 1):
        snapshot = engine.record(index, "recall", correct)
    assert snapshot.accuracy == 0.5
    assert snapshot.state == "CLOSED"


def test_steady_state_has_no_transitions() -> None:
    engine = DriftEngine()
    for category in CATEGORIES:
        engine.prime(category, [True] * 20)
    for index in range(1, 201):
        engine.record(index, CATEGORIES[(index - 1) % len(CATEGORIES)], True)
    assert engine.transitions == ()


def test_threshold_is_configurable() -> None:
    result = run(21, threshold=0.95)
    assert result["transitions"][0]["decision_index"] == 217
    assert result["transitions"][0]["accuracy"] < 0.95


def test_break_is_scoped_to_recall() -> None:
    engine = DriftEngine()
    for category in CATEGORIES:
        engine.prime(category, [True] * 20)
    snapshots = engine.inject_regime_break(outcomes=[False] * 20)
    assert snapshots[-1].category == "recall"
    assert engine.snapshot("maintenance").state == "OPEN"


def test_scorer_reference_is_not_mutated() -> None:
    scorer = {"revision": 7}
    engine = DriftEngine(scorer=scorer)
    engine.prime("recall", [True] * 20)
    engine.inject_regime_break(outcomes=[False] * 20)
    assert scorer == {"revision": 7}
