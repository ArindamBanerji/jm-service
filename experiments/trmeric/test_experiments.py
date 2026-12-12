"""Offline acceptance checks for the synthetic Trmeric evaluation suite."""

import json

import numpy as np
import pytest

from experiments.trmeric import eval_harness as h
from experiments.trmeric import exp_1_learning_curve as ex1
from experiments.trmeric import exp_2_factor_discovery as ex2
from experiments.trmeric import exp_3_conservation_gate as ex3
from experiments.trmeric import exp_4_propagation as ex4
from experiments.trmeric import exp_5_transfer as ex5


@pytest.fixture(scope="module")
def curve() -> h.Row:
    return ex1.run(hosted=False)


@pytest.fixture(scope="module")
def discovery() -> h.Row:
    return ex2.run()


@pytest.fixture(scope="module")
def regime() -> h.Row:
    return ex3.run()


def test_learning_curve_monotonic(curve: h.Row) -> None:
    # Test the learning trend. Individual checkpoints are unsmoothed estimates.
    points = curve["summary"]
    ys = [p["gae_mean"] for p in points]
    assert ys[-1] > ys[0]
    assert np.polyfit(h.CHECKPOINTS, ys, 1)[0] > 0
    for i, value in enumerate(ys):
        assert value == pytest.approx(
            np.mean(
                [r["series"][i]["gae"]["overall"]["accuracy"] for r in curve["runs"]]
            )
        )


def test_learning_curve_crosses_threshold(curve: h.Row) -> None:
    assert curve["summary"][2]["decisions"] == 60
    assert curve["summary"][2]["gae_mean"] > 0.70
    assert curve["first_above_80"] == next(
        (p["decisions"] for p in curve["summary"] if p["gae_mean"] > 0.8), None
    )


def test_learning_curve_all_enterprises(curve: h.Row) -> None:
    for trial in curve["runs"]:
        rates = trial["series"][-1]["gae"]["per_enterprise"]
        assert set(rates) == set(h.ENTERPRISES)
        assert min(v["accuracy"] for v in rates.values()) > 0.5


def test_learning_curve_json_schema(curve: h.Row) -> None:
    assert len(json.loads(json.dumps(curve, allow_nan=False))["runs"]) == 5
    for trial in curve["runs"]:
        train, test, full = h.split(trial["seed"])
        assert len(train) == 245 and len(test) == 105 and len(full) == 350
        assert [r["id"] for r in train] == trial["train_ids"]
        assert [r["id"] for r in test] == trial["test_ids"]
        assert not set(trial["train_ids"]).intersection(trial["test_ids"])
        assert [p["decisions"] for p in trial["series"]] == list(h.CHECKPOINTS)
        for p in trial["series"]:
            m = p["gae"]
            assert p["jm"] is None and set(m["per_category"]) == set(h.ACTIONS)
            assert (
                sum(
                    sum(v.values())
                    for cat in m["confusion"].values()
                    for v in cat.values()
                )
                == 105
            )
            lo, hi = m["overall"]["ci95"]
            assert lo <= m["overall"]["accuracy"] <= hi
    assert h.rate(30, 40)["ci95"] == pytest.approx([0.5980574093, 0.8581303210])


def test_factor_discovery_novatech_leader(discovery: h.Row) -> None:
    assert discovery["enterprises"]["NovaTech"]["ranking"][0] == "technical_risk"


def test_factor_discovery_greenscale_leader(discovery: h.Row) -> None:
    assert discovery["enterprises"]["GreenScale"]["ranking"][0] == "sponsor_engagement"


def test_factor_discovery_fieldforce_leader(discovery: h.Row) -> None:
    assert (
        discovery["enterprises"]["FieldForce"]["ranking"][0] == "resource_availability"
    )
    for item in discovery["enterprises"].values():
        assert set(item["ranking"]) == set(h.FACTORS)
        assert (
            sum(sum(cell) for cell in item["support"].values())
            == len(set(item["train_ids"]))
            == 100
        )


def test_regime_break_accuracy_drops(regime: h.Row) -> None:
    assert regime["post"]["accuracy"] < regime["pre"]["accuracy"]
    assert regime["post"]["accuracy"] < regime["pre_last_60"]["accuracy"]
    assert len(regime["changed_actions"]) == 18
    t = regime["timeline"]
    assert all(p["original_action"] == p["verified_action"] for p in t[:140])
    assert sum(p["original_action"] != p["verified_action"] for p in t[140:]) == 18


def test_conservation_gate_responds(regime: h.Row) -> None:
    assert regime["closures"]
    for category, closure in regime["closures"].items():
        assert category in regime["affected_categories"]
        t = regime["timeline"]
        assert t[139]["gates"][category]["status"] == "OPEN"
        assert t[closure["decision"] - 2]["gates"][category]["status"] == "OPEN"
        assert t[closure["decision"] - 1]["gates"][category]["status"] == "CLOSED"
        assert closure["latency"] == closure["decision"] - 140


def test_regime_break_json_schema(regime: h.Row) -> None:
    timeline = json.loads(json.dumps(regime, allow_nan=False))["timeline"]
    assert (
        len(timeline) == 200
        and regime["pre"]["total"] == 140
        and regime["post"]["total"] == 60
    )
    for p in timeline:
        assert p["action_correct"] == (p["prediction"] == p["verified_action"])
        assert p["delivery_outcome_correct"] is None
        for g in p["gates"].values():
            expected = 23.53 / (g["alpha"] * g["V"]) if g["alpha"] else None
            assert (
                g["theta_min"] == pytest.approx(expected)
                if expected
                else g["theta_min"] is None
            )
            assert (g["status"] == "OPEN") == bool(expected and g["signal"] >= expected)


@pytest.fixture(scope="module")
def stall() -> h.Row:
    return ex4.run()


@pytest.fixture(scope="module")
def transfer() -> h.Row:
    return ex5.run(hosted=False)


def test_propagation_changes_action(stall: h.Row) -> None:
    changed = [
        e
        for e in stall["effects"]
        if e["independent"]["action"] != e["propagated"]["action"]
    ]
    assert 1 <= sum(e["direct"] for e in changed) == stall["direct_changed"] <= 3
    assert len(changed) == stall["downstream_changed"]
    assert all(e["paths"] for e in changed)
    assert stall["closed_categories"] == [
        c
        for c in h.ACTIONS
        if stall["gates_before"][c]["status"] == "OPEN"
        and stall["gates_after"][c]["status"] == "CLOSED"
    ]
    assert stall["closed_categories"]


def test_propagation_increases_risk(stall: h.Row) -> None:
    graph = stall["graph"]
    weights = {
        (e["source"], e["target"]): stall["default_weights"][e["relationship"]]
        for e in graph["edges"]
    }
    for e in stall["effects"]:
        pre, post = e["pre_factors"], e["post_factors"]
        if not e["paths"]:
            assert post == pre and e["propagated"] == e["independent"]
            continue
        impacts = []
        for path in e["paths"]:
            ids = path["nodes"]
            assert ids[0] == stall["root"]["id"] and ids[-1] == e["id"]
            assert len(ids) == len(set(ids))
            impacts.append(
                np.prod([weights[edge] for edge in zip(ids, ids[1:])]) / (len(ids) - 1)
            )
        assert e["impact"] == pytest.approx(max(impacts))
        assert post["technical_risk"] == pytest.approx(
            min(1, pre["technical_risk"] + max(impacts))
        )
        assert post["technical_risk"] > pre["technical_risk"]
        assert post["sponsor_engagement"] == pytest.approx(
            max(0, pre["sponsor_engagement"] - max(impacts))
        )
        assert all(
            post[k] == pre[k]
            for k in set(h.FACTORS) - {"technical_risk", "sponsor_engagement"}
        )


def test_propagation_json_schema(stall: h.Row) -> None:
    from graphlib import CycleError

    result = json.loads(json.dumps(stall, allow_nan=False))
    assert result["label"] == "Simulated — JM v3 Roadmap"
    assert (
        result["root"]["decision"],
        result["root"]["planned"],
        result["root"]["verified"],
    ) == (101, "approve", "defer")
    assert len(set(result["training_ids"])) == 100
    assert set(result["training_ids"]).isdisjoint(
        n["id"] for n in result["graph"]["nodes"]
    )
    assert sum(e["direct"] for e in result["effects"]) == 3
    assert sum(bool(e["paths"]) for e in result["effects"]) == 7
    assert sum(len(e["paths"]) == 2 for e in result["effects"]) == 1
    assert all(v["total"] == 7 for v in result["paired_downstream_accuracy"].values())
    # Introduce a downstream cycle without changing the root's indegree.
    graph = result["graph"]
    parent = next(e for e in graph["edges"] if e["relationship"] == "feeds_data_to")
    graph["edges"].append(
        dict(source=parent["target"], target=parent["source"], relationship="blocks")
    )
    with pytest.raises(CycleError):
        ex4.propagation(graph, result["root"]["id"])


def test_transfer_beats_cold_at_checkpoint_10(transfer: h.Row) -> None:
    first = transfer["summary"][0]
    assert first["decisions"] == 10
    assert first["means"]["blended"] > first["means"]["cold"]


def test_transfer_converges_by_checkpoint_80(transfer: h.Row) -> None:
    last = transfer["summary"][-1]
    means = list(last["means"].values())
    assert last["decisions"] == 80
    assert max(means) - min(means) <= 0.05


def test_transfer_all_arms_above_chance(transfer: h.Row) -> None:
    for i, point in enumerate(transfer["summary"]):
        for arm in ex5.ARMS:
            measured = [
                r["arms"][arm]["series"][i]["overall"]["accuracy"]
                for r in transfer["runs"]
            ]
            assert point["means"][arm] == pytest.approx(np.mean(measured))
            assert min(measured) > 0.25


def test_transfer_json_schema(transfer: h.Row) -> None:
    result = json.loads(json.dumps(transfer, allow_nan=False))
    assert result["jm"]["status"] == "offline"
    assert result["source_counts"] == {"NovaTech": 120, "GreenScale": 115}
    cold, nova, blend = (np.asarray(result["priors"][a]) for a in ex5.ARMS)
    assert blend.shape == (4, 4, 6) and np.all(cold == 0.5)
    np.testing.assert_allclose(
        blend, (nova + np.array(result["greenscale_centroids"])) / 2
    )
    for seed, trial in zip(h.SEEDS, result["runs"], strict=True):
        assert seed == trial["seed"]
        train, test = set(trial["train_ids"]), set(trial["test_ids"])
        assert len(train) == 80 and len(test) == 35 and train.isdisjoint(test)
        assert all(k.startswith("TRM-FF-") for k in train | test)
        for arm in trial["arms"].values():
            assert [p["decisions"] for p in arm["series"]] == list(ex5.POINTS)
            assert arm["day_one"]["decisions"] == 0
            for p in arm["series"]:
                metric = p["overall"]
                assert metric == h.rate(metric["correct"], len(test))
