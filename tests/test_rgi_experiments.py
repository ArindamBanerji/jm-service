from collections import Counter
from copy import deepcopy

import numpy as np
import pytest

import exp_rgi_fixes_and_exps_v1 as exp


@pytest.mark.parametrize("glvq", [False, True])
def test_verified_override_moves_both_profiles(glvq: bool) -> None:
    model = exp.scorer(1, ["a", "b", "c"], 2, glvq)
    row = dict(c=0, x=np.array([0.8, 0.9]), y=2)
    issued = exp.issue(model, row)
    row["y"] = (issued[0] + 1) % 3
    params = model.prototypes if glvq else model.mu
    before = params.copy()
    counts: Counter = Counter()
    exp.feedback(model, row, issued, "explicit", counts)
    for action, sign in [(issued[0], 1), (row["y"], -1)]:
        distance = lambda v: np.linalg.norm(v[0, action] - row["x"], axis=-1).min()
        assert sign * (distance(params) - distance(before)) > 0
    assert counts["changed"] == counts["verified_action_labels"] == 1


def test_gap_ties_and_permutation() -> None:
    assert exp.gap([0.4, 0.2, 0.4]) == 0
    assert exp.gap([0.1, 0.6, 0.3]) == exp.gap([0.3, 0.1, 0.6]) == 0.3


def test_inferred_competitor_and_skip() -> None:
    base = exp.scorer(1, ["a", "b", "c"], 2, True)
    row = dict(c=0, x=np.array([0.7, 0.1]), y=2)
    issued = exp.issue(base, row)
    row["y"] = (issued[0] + 1) % 3
    for mode in ("binary", "repel"):
        model = deepcopy(base)
        counts: Counter = Counter()
        exp.feedback(model, row, issued, mode, counts)
        changed = np.any(model.prototypes != base.prototypes, axis=(0, 2, 3))
        assert sum(changed) == (2 if mode == "binary" else 1)
        assert changed[issued[0]] and not counts["verified_action_labels"]
        model.freeze()
        exp.feedback(model, row, issued, mode, counts)
        assert counts["changed"] == counts["skipped_or_unchanged"] == 1


def test_locked_panel_and_frozen_geometry() -> None:
    rows, actions = exp.load_cases("synthetic")
    w, s, p = exp.split(rows, 0, 40, 60)
    assert len({r["id"] for r in w + s + p}) == len(w) + len(s) + len(p) == 200
    base = exp.scorer(4, actions, 6)
    before = base.mu.copy()
    result = exp.arm(base, s, p, "frozen", 0, len(actions), 2)
    assert np.array_equal(base.mu, before)
    assert len(result["checkpoints"]) == 5
    assert all(np.sum(c["confusion"]) == 60 for c in result["checkpoints"])


def test_recurrence_compares_same_later_invoices() -> None:
    records = exp.recurrence(0)
    panels: dict[tuple[str, str], list[str]] = {}
    for row in records:
        key = row["cohort"], row["pattern"]
        cases = [i for _, i, _, _ in row["pairs"]]
        assert panels.setdefault(key, cases) == cases
        assert row["introduced"] - row["fixed"] == sum(
            b - a for _, _, a, b in row["pairs"]
        )
    assert {r["corrections"] for r in records} == {1, 5, 10}


def test_coverage_accounts_for_each_case() -> None:
    rows, actions = exp.load_cases("synthetic")
    model = exp.scorer(4, actions, 6)
    for r in exp.coverage(model, rows, 2).values():
        assert r["automated"] + r["reviews"] == len(rows)
        assert r["high_cost_errors"] <= r["errors"] <= r["automated"]
        assert r["qualifying_coverage"] == 0
