"""Round-three protocol and archive regressions."""

import json
from copy import deepcopy
import numpy as np
import exp_rgi_round3_v1 as exp


def test_saved_comparator_and_denominator():
    old = json.loads((exp.ROOT / "exp_rgi_round2_results.json").read_bytes())
    result = exp.corrected(old)
    extracted = result["history"]["synthetic/extracted/100"]
    assert (
        round(
            extracted["comparisons"]["explicit-frozen"]["net_errors_avoided_per_1000"][
                0
            ]
        )
        == 58
    )
    invoice = result["history"]["invoice/native/1000"]
    assert (
        invoice["percent"]["frozen"]
        > invoice["percent"]["explicit"]
        > invoice["percent"]["logistic"]
    )
    assert invoice["distinct_clusters"] == 7
    assert result["selection"]["synthetic/before"]["common"]["count"] == 91
    assert old["actions"]["synthetic"] == [
        "discharge",
        "monitor",
        "escalate",
        "refer_specialist",
    ]
    assert result["gates"]["synthetic"]["explicit"] == dict(
        gate={"OPEN": 600}, permission={"SHADOW": 600}
    )
    assert old["hashes"][exp.r1.S2P.name] == exp.sha(exp.r1.S2P)
    runs = old["exp1"]["synthetic"]["native"]["sizes"]["100"]["runs"]
    assert len({i for r in runs for i in r["panel"]}) == 194
    for run in runs:
        h, s, p = (set(run[k]) for k in ("history", "stream", "panel"))
        assert [len(h), len(s), len(p), len(h | s | p)] == [100, 40, 60, 200]


def test_delayed_verified_mean_duplicate_and_rollback():
    rows = exp.fresh_cases(35, 20)
    model = exp.r1.scorer(4, ["a", "b", "c", "d"], 6)
    prior = deepcopy(model)
    count = np.zeros((4, 4), int)
    seen: set[str] = set()
    scored = [exp.issue(model, r) for r in rows]
    for r, s in reversed(list(zip(rows, scored))):
        exp.update(model, r, s, "stream_mean", count, seen)
    counts, sums = exp.stats(rows, model.mu.shape)
    np.testing.assert_allclose(model.mu, exp.centers(counts, sums, 0))
    assert (
        exp.update(model, rows[0], scored[0], "stream_mean", count, seen)[-2]
        == "duplicate"
    )
    np.testing.assert_array_equal(count, counts)
    assert np.all(prior.mu == 0.5) and prior.decision_count == 0
    assert np.allclose(
        exp.predictions(model, rows), [exp.issue(model, r)[0] for r in rows]
    )


def test_shrinkage_and_counts_do_not_grant_permission():
    rows = exp.fresh_cases(10, 12)
    count, sums = exp.stats(rows, (4, 4, 6))
    means = exp.centers(count, sums, 4)
    assert np.isfinite(means).all()
    c, y = rows[0]["c"], rows[0]["y"]
    np.testing.assert_allclose(
        means[c, y],
        (sums[c, y] + 4 * sums[:, y].sum(0) / count[:, y].sum()) / (count[c, y] + 4),
    )
    assert exp.r2.shadow_path([], np.array([]), rows)[1] == ["SHADOW"] * len(rows)


def test_gate_authorization_revocation_and_recovery():
    result = exp.gate_trial()
    rows = result["rows"]
    assert rows[10]["permission"] == "SHADOW" and rows[10]["verified"] == 10
    assert result["grant"] == 80 and rows[80]["gate"] == "OPEN"
    assert rows[110]["gate"] == "OPEN" and result["admin_revoke"] == "PROPOSE"
    assert rows[139]["verified"] < 100
    assert 140 < result["deterioration_revoke"] < result["recovery"]
    assert result["simulated_errors_while_authorized"] == sum(
        not r["correct"] for r in rows if r["permission"] == "ACT"
    )


def test_conservation_guard_and_counter_only_restoration():
    rows = exp.fresh_cases(40, 20)
    model = exp.r1.scorer(4, exp.r1.ACTIONS, 6)
    before = model.mu.copy()
    counts = np.zeros((4, 4), int)
    seen: set[str] = set()
    model.min_confidence = 1
    rec = exp.update(
        model, rows[0], exp.issue(model, rows[0]), "stream_mean", counts, seen
    )
    assert rec[-2] == "gated_low_confidence" and counts.sum() == 0 and len(seen) == 1
    np.testing.assert_array_equal(model.mu, before)
    candidate = deepcopy(model)
    candidate.counts[:] = 30
    assert candidate.decision_count == model.decision_count and np.all(
        model.counts == 0
    )


def test_unseen_supplier_independent_of_anchor_and_problem():
    panel = [dict(supplier=s, problem=p) for s in ("a", "b", "c") for p in ("p", "q")]
    cells = exp.transfer_groups("a", "p", panel, {"c"})
    assert cells == {
        "same/same": [0],
        "same/different": [1],
        "different/same": [2, 4],
        "different/different": [3, 5],
        "unseen": [4, 5],
    }


def test_replay_changes_geometry_with_zero_new_evidence():
    rows, actions = exp.r1.load_cases("nhamcs")
    model = exp.r2.make_model(rows, actions, "nhamcs")
    before = model.prototypes.copy()
    exp.replay_geometry(model, rows[0])
    assert model.decision_count == 0 and sum(model._verified_count.values()) == 0
    assert not np.array_equal(model.prototypes, before)


def test_batch_scoring_precedes_labels_and_panel_cannot_change_training():
    rows = exp.fresh_cases(771, 80)
    a = exp.crossed(rows[:20], rows[20:40], rows[40:], 4, exp.r1.ACTIONS, 3)
    b = exp.crossed(
        rows[:20],
        rows[20:40],
        [dict(r, y=(r["y"] + 1) % 4) for r in rows[40:]],
        4,
        exp.r1.ACTIONS,
        3,
    )
    for k in a["arms"]:
        assert a["arms"][k]["predictions"] == b["arms"][k]["predictions"]
    frozen = a["arms"]["history/frozen"]["audit"]
    learning = a["arms"]["history/explicit"]["audit"]
    assert [x[1] for x in frozen] == [x[1] for x in learning]
    assert [x[:-1] for x in learning] == [
        x[:-1] for x in b["arms"]["history/explicit"]["audit"]
    ]
