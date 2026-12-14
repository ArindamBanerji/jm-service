"""Offline controls for the blocked-feedback Round 4 experiments."""

import json

import numpy as np
import pytest

import audit_v4 as audit
import exp_rgi_round4_v1 as r4


def example(
    mode: str = "explicit",
) -> tuple[r4.Arm, np.ndarray, np.ndarray, np.ndarray]:
    x, c, y = audit.cases(777, 90)
    return r4.Arm(audit.start(x, c, y, []), mode, np.zeros((4, 4), int)), x, c, y


def test_temporal_leakage() -> None:
    arm, x, c, y = example()
    other, *_ = example()
    changed = y.copy()
    changed[20:40] = (changed[20:40] + 1) % 4
    changed[50:] = (changed[50:] + 2) % 4
    a = r4.journey(arm, x, c, y, range(40), range(50, 90))
    b = r4.journey(other, x, c, changed, range(40), range(50, 90))
    assert a["stream_predictions"] == b["stream_predictions"]
    assert [e[1] for e in a["events"]] == [0] * 20 + [1] * 20
    assert not np.array_equal(arm.model.mu, other.model.mu)
    # Test labels affect evaluation only, including intermediate panel evaluations.
    arm2, *_ = example()
    changed[:40] = y[:40]
    d = r4.journey(arm2, x, c, changed, range(40), range(50, 90))
    assert d["predictions"] == a["predictions"]
    assert np.array_equal(arm.model.mu, arm2.model.mu)


def test_reordered_and_duplicate_receipts() -> None:
    arm, x, c, _ = example("running")
    issued = arm.issue([7, 9], x, c)
    # Both feedback messages precede the duplicate, and arrive in reverse issue order.
    arm.resolve([(9, True, None), (7, True, None), (9, True, None)])
    for cat in set(c[[7, 9]]):
        members = [r for r in issued if r.category == cat]
        assert arm.model.mu[cat, 0] == pytest.approx(
            np.mean([r.factors for r in members], axis=0)
        )
    state = arm.state()
    assert arm.resolve([(7, True, None)]) == []
    assert arm.state() == state
    with pytest.raises(ValueError, match="already issued"):
        arm.issue([9], x, c)


def test_partial_batch() -> None:
    arm, x, c, y = example()
    row = r4.journey(arm, x, c, y, range(23), range(50, 90))
    assert [m["n"] for m in row["batches"]] == [20, 3]
    assert len(arm.final) == len(row["stream_predictions"]) == 23
    assert len(row["checkpoints"]) == 3


def test_missing_classes_and_cost_direction() -> None:
    costly = r4.COSTLY
    metrics = r4.scores(np.array([costly, costly, 0]), np.array([0, costly, 1]))
    assert metrics["recall_pct"][costly] == 50
    assert metrics["recall_pct"][3] is None
    assert metrics["macro_pct"] == 25
    assert metrics["weighted_loss"] == 6
    assert metrics["confusion"][costly][0] == 1


def test_state_round_trip_preserves_pending_feedback_and_future_updates() -> None:
    arm, x, c, y = example()
    arm.issue([0, 1], x, c)
    arm.resolve([(1, True, None)])
    clone = r4.Arm.restore(json.loads(json.dumps(arm.state())))
    for m in (clone, arm):
        received = m.pending[0]
        m.resolve([(0, received.prediction == y[0], int(y[0]))])
    assert arm.state() == clone.state()
    assert arm.issue([2], x, c) == clone.issue([2], x, c)


def test_rollback_preserves_geometry_and_evidence() -> None:
    arm, x, c, _ = example()
    arm.issue([0], x, c)
    original = arm.state()
    assert arm.resolve([(0, False, 1)], commit=False)[0][-1]
    assert arm.state() == original
    arm.resolve([(0, False, 1)])
    assert not np.array_equal(arm.model.mu, original["mu"])


def test_rejected_update_isolated_even_after_valid_receipt() -> None:
    arm, x, c, _ = example()
    arm.issue([0, 1], x, c)
    original = arm.state()
    with pytest.raises(ValueError, match="Unknown receipt"):
        arm.resolve([(0, True, None), (99, True, None)])
    assert arm.state() == original
    arm.model.min_confidence = 1.0
    original = arm.state()
    with pytest.raises(ValueError, match="guard rejected"):
        arm.resolve([(1, False, 1)])
    assert arm.state() == original
