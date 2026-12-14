"""Leakage, historical parity and accounting controls for the two simulations."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

import exp_rgi_compounding_v1 as exp


@pytest.fixture(scope="module")
def trajectory() -> dict[str, Any]:
    return exp.sweep(80000)


@pytest.fixture(scope="module")
def shifts() -> dict[str, Any]:
    return exp.drift(90000)


def test_every_evaluation_panel_disjoint_from_past_and_future_training(
    trajectory: dict,
) -> None:
    train = set(exp.training_ids())
    history = set(range(4900, 5000))
    assert len(train) == 2000 and not history & train
    occupied = train | history
    for panel, end in zip(trajectory["panels"], exp.POINTS, strict=True):
        ids = set(panel["case_ids"])
        assert panel["checkpoint"] == end
        assert len(ids) == 400 and not ids & occupied
        occupied.update(ids)


def test_frozen_geometry_and_update_counts_are_constant(trajectory: dict) -> None:
    x, c, y = exp.dataset(trajectory["seed"])
    base = exp.initial(x, c, y)
    for row in trajectory["panels"]:
        assert row["frozen"]["geometry_sha256"] == exp.digest(base.mu.tobytes())
        assert row["frozen"]["updates"] == base.decision_count
        assert row["learning"]["updates"] == base.decision_count + row["checkpoint"]


def test_arms_score_the_same_fresh_cases(trajectory: dict) -> None:
    x, c, y = exp.dataset(trajectory["seed"])
    active = exp.initial(x, c, y)
    control = active.mu.copy()
    ids = exp.training_ids()
    begin = 0
    for row in trajectory["panels"]:
        for lo in range(begin, row["checkpoint"], 20):
            issued = exp.audit.issue(active, x, c, ids[lo : lo + 20])
            exp.audit.learn(active, x, c, y, issued)
        begin = row["checkpoint"]
        panel = row["case_ids"]
        assert row["labels"] == y[panel].tolist()
        for name, geometry in (("learning", active.mu), ("frozen", control)):
            pred = exp.audit.predict(geometry, x[panel], c[panel])
            assert pred.tolist() == row[name]["predictions"]
            assert exp.metrics(y[panel], pred) == row[name]["metrics"]


def test_first_checkpoint_exact_round4_archive(trajectory: dict) -> None:
    old = json.loads((exp.ROOT / "exp_rgi_round4_results.json").read_bytes())
    ref = next(
        r for r in old["history"]["100"]["runs"] if r["seed"] == trajectory["seed"]
    )
    p = trajectory["panels"][0]
    exp.assert_parity(p, ref)
    assert p["case_ids"] == list(range(5500, 5900))


def test_all_cumulative_correct_and_costly_misses_reconcile(shifts: dict) -> None:
    y = np.array(shifts["labels"])
    for arm in exp.ARMS:
        p = np.array(shifts["predictions"][arm])
        axis = [b[arm] for b in shifts["batches"]]
        for field, bits in (
            ("cumulative_correct", y == p),
            ("cumulative_costly_misses", (y == exp.COSTLY) & (p != y)),
        ):
            totals = np.array([b[field] for b in axis])
            assert len(totals) == 100 and np.all(np.diff(totals) >= 0)
            np.testing.assert_array_equal(totals, np.cumsum(bits)[19::20])
        np.testing.assert_allclose(
            [b["accuracy_pct"] for b in axis],
            100 * (y == p).reshape(-1, 20).mean(axis=1),
        )


def test_shift_boundaries_and_returns() -> None:
    x = np.full((2000, 6), 0.25)
    y = np.arange(2000) % 4
    sx, sy = exp.shifted(x, y)
    np.testing.assert_array_equal(
        np.flatnonzero(np.any(sx != x, axis=1)), np.arange(400, 800)
    )
    np.testing.assert_array_equal(sx[400:800, :2], 1 - x[400:800, :2])
    np.testing.assert_array_equal(sx[:, 2:], x[:, 2:])
    np.testing.assert_array_equal(np.flatnonzero(sy != y), np.arange(1200, 1600))
    np.testing.assert_array_equal(sy[1200:1600], (y[1200:1600] + 1) % 4)


def test_case_predictions_reproducible(trajectory: dict, shifts: dict) -> None:
    assert exp.sweep(80000) == trajectory
    assert exp.drift(90000) == shifts


def test_late_feedback_and_diagnostic_freeze(shifts: dict) -> None:
    x, c, y = exp.dataset(90000)
    control = exp.initial(x, c, y)
    train = exp.training_ids()
    sx, sy = exp.shifted(x[train], y[train])
    categories = c[train]
    for lo in (0, 20):
        p = exp.audit.predict(control.mu, sx[lo : lo + 20], categories[lo : lo + 20])
        assert p.tolist() == shifts["predictions"]["learning"][lo : lo + 20]
    for idx, b in enumerate(shifts["batches"]):
        assert b["verified_stream_cases_at_issue"] == max(0, (idx - 1) * 20)
        assert b["checkpoint_source_end"] == (
            -1 if idx < 20 else 400 if idx < 60 else 1200
        )
    # Rebuild both snapshots with only the receipts mature at the end of the stable period.
    issued_scores: dict[int, Any] = {}
    for lo in range(0, 1200, 20):
        if lo >= 40:
            old = [(i, issued_scores[i]) for i in range(lo - 40, lo - 20)]
            exp.audit.learn(control, sx, categories, sy, old)
        issued_scores.update(
            exp.audit.issue(control, sx, categories, range(lo, lo + 20))
        )
        if lo + 20 in (400, 1200):
            start = lo + 20
            p = exp.audit.predict(
                control.mu, sx[start : start + 800], categories[start : start + 800]
            )
            assert (
                p.tolist() == shifts["predictions"]["checkpoint"][start : start + 800]
            )


def test_exponent_is_fit_in_accuracy_gap_units() -> None:
    t = np.array(exp.POINTS, float)
    scale, exponent = exp.power_fit(t, 0.003 * t**1.387)
    assert exponent == pytest.approx(1.387, abs=1e-5)
    assert scale == pytest.approx(0.003, rel=1e-4)
    assert exp.recovery(np.zeros(2000, bool), 400) == 100
    assert exp.recovery(np.r_[np.ones(400, bool), np.zeros(1600, bool)], 400) is None
