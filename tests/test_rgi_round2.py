"""Protocol invariants for the offline RGI experiments."""

from copy import deepcopy

import numpy as np

import exp_rgi_round2_v1 as r2
from exp_rgi_fixes_and_exps_v1 import Row


def cases(count: int) -> list[Row]:
    return [
        dict(id=str(i), c=0, x=np.array([i / count, 0.5]), y=i % 2)
        for i in range(count)
    ]


def test_histories_are_nested_and_future_is_locked() -> None:
    rows = cases(1000)
    pool, stream, panel = r2.history_split(rows, "nhamcs", 4)
    ids = [{r["id"] for r in block} for block in (pool, stream, panel)]
    assert list(map(len, ids)) == [700, 100, 200]
    assert len(set.union(*ids)) == 1000
    assert pool[-500:][-50:] == pool[-50:]
    assert r2.history_split(rows, "nhamcs", 4) == (pool, stream, panel)


def test_batch_scored_before_feedback_and_frozen_clone_unchanged(monkeypatch) -> None:
    rows = cases(23)
    base = r2.make_model(rows, ["a", "b"], "synthetic")
    before = base.mu.copy()
    calls = []
    original_issue = r2.issue
    original_feedback = r2.r1.feedback

    def tracked_issue(model, row):
        calls.append("score")
        return original_issue(model, row)

    def tracked_feedback(*args, **kwargs):
        calls.append("feedback")
        return original_feedback(*args, **kwargs)

    monkeypatch.setattr(r2, "issue", tracked_issue)
    monkeypatch.setattr(r2.r1, "feedback", tracked_feedback)
    r2.learn(deepcopy(base), rows)
    assert (
        calls == ["score"] * 20 + ["feedback"] * 20 + ["score"] * 3 + ["feedback"] * 3
    )
    np.testing.assert_array_equal(before, base.mu)


def test_text_features_and_corruption_are_label_independent() -> None:
    rows = cases(3)
    texts = {r["id"]: "BP 90/50; critically abnormal; high concern" for r in rows}
    for view in ("extracted", "noisy", "missing"):
        a = r2.feature_view(rows, view, texts)
        b = r2.feature_view(
            [dict(r, y=1 - r["y"], x=np.zeros(2)) for r in rows], view, texts
        )
        for first, second in zip(a, b):
            np.testing.assert_array_equal(first["x"], second["x"])
            assert len(first["x"]) == 6 and np.all(
                (first["x"] >= 0) & (first["x"] <= 1)
            )


def test_thresholds_keep_ties_and_apply_cost_and_support() -> None:
    pred = np.array([0] * 10 + [1] * 4)
    gap = np.array([0.8] * 5 + [0.2] * 5 + [0.9] * 4)
    labels = np.array([0] * 5 + [1] * 9)
    for by_action in (False, True):
        assert r2.fit_limits(pred, gap, labels, 1, 2, 0.9, by_action) == [0.8, None]
        assert r2.fit_limits(pred, gap, 1 - pred, 1, 2, 0.8, by_action) == [None, None]


def test_real_shadow_gate_ignores_future_labels_and_closes_with_pending_volume() -> (
    None
):
    cal = cases(100)
    panel = cases(110)
    p = np.asarray([r["y"] for r in cal])
    states, permissions = r2.shadow_path(cal, p, panel)
    assert (states[0], permissions[0]) == ("OPEN", "ACT")
    assert (states[-1], permissions[-1]) == ("CLOSED", "SHADOW")
    assert r2.shadow_path(cal, p, [dict(r, y=1 - r["y"]) for r in panel]) == (
        states,
        permissions,
    )


def test_selectors_never_read_unreviewed_labels_and_respect_budget() -> None:
    block = cases(20)
    seen = [(block[0], 0)]
    scores = [(i % 2, i / 20, 0.6) for i in range(20)]
    stripped = [{k: v for k, v in r.items() if k != "y"} for r in block]
    for strategy in r2.STRATEGIES:
        for budget in r2.BUDGETS:
            n = round(len(block) * budget)
            a = r2.select_reviews(
                block, scores, seen, strategy, n, np.random.default_rng(0), 1
            )
            b = r2.select_reviews(
                stripped, scores, seen, strategy, n, np.random.default_rng(0), 1
            )
            assert a == b and len(set(a)) == n


def test_paired_bootstrap_moves_repeated_cases_together() -> None:
    values = np.array([[1, 1], [-1, 1], [0, 1]])
    draws = r2.cluster_draws(["same", "same", "other"], values)
    assert draws.shape == (2001, 2)
    assert np.all(draws[:, 0] == 0)
    assert r2.verdict(r2.interval(draws[:, 0])) == "inconclusive"


def test_invoice_history_reserves_later_suppliers() -> None:
    rows = [
        dict(id=f"{s}-{m}", supplier=str(s), date=f"2026-{m:02d}-01")
        for s in range(10)
        for m in range(1, 13)
    ]
    history, stream, panel = r2.history_split(rows, "invoice", 0)
    assert max(r["date"] for r in history) < min(r["date"] for r in stream)
    assert max(r["date"] for r in stream) < min(r["date"] for r in panel)
    assert {r["supplier"] for r in panel}.isdisjoint(
        r["supplier"] for r in history + stream
    )


def test_pair_corrections_are_local_and_all_doses_share_future_invoices() -> None:
    rows = [
        dict(
            id=f"{supplier}-{problem}-{month}-{i}",
            supplier=supplier,
            date=f"2026-{month}-01",
            problem=problem,
            c=0,
            x=np.array([0.5, 0.5]),
            y=label,
        )
        for month, count, label in (("01", 2, 0), ("05", 25, 1), ("11", 2, 1))
        for supplier in ("A", "B", "C", "D")
        for problem in ("purchase", "freight")
        for i in range(count)
    ]
    result = r2.recurrence_experiment(rows)
    assert result["eligible_anchors"]["25"] > 0
    for anchor in result["anchors"]:
        panel = result["panels"][anchor["seed"]]
        assert set(anchor["reviewed"]).isdisjoint(panel["ids"])
        assert set(anchor["checkpoints"]) == {"1", "5", "10", "25"}
        for point in anchor["checkpoints"].values():
            guesses = point["predictions"]
            assert len(guesses["frozen"]) == len(panel["ids"])
            for i, (supplier, problem) in enumerate(
                zip(panel["suppliers"], panel["problems"])
            ):
                same_pair = (supplier, problem) == (
                    anchor["supplier"],
                    anchor["problem"],
                )
                assert guesses["pair_lookup"][i] == (
                    1 if same_pair else guesses["frozen"][i]
                )
