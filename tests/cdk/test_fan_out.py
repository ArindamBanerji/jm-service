import json
from copy import deepcopy

import numpy as np
import pytest

from experiments.cdk.fan_out import (
    ROOT,
    SPACES,
    Space,
    deliver_due,
    orders_from,
    summary,
    replay_arm,
)
from experiments.cdk.replay import Arm, Row


@pytest.fixture(scope="module")
def inputs():
    base = ROOT / "fixtures/cdk"
    schema = json.loads((base / "schema.json").read_bytes())["surfaces"]
    orders = orders_from(json.loads((base / "ford_midsize/EX-5.json").read_bytes()))
    return orders, schema


@pytest.fixture(scope="module")
def paired(inputs):
    orders, schema = inputs
    return [replay_arm(orders, schema, m) for m in ("fan_out", "sequential", "frozen")]


def test_independent_scorers(inputs, paired):
    _, schema = inputs
    arms = [Space(s, "fan_out", schema[s]).arm for s in SPACES]
    for i, a in enumerate(arms):
        for b in arms[i + 1 :]:
            assert not np.shares_memory(a.scorer.mu, b.scorer.mu)
            assert a.history is not b.history
    assert all(
        r["revision"] == 0 and not r["changed_coordinates"] for r in paired[2].values()
    )


def test_fan_out_vs_sequential_parity(inputs, paired):
    orders, _ = inputs
    parallel, sequential, _ = paired
    for s in SPACES:
        expected = [o[s]["case_id"] for o in orders]
        assert [r["case_id"] for r in parallel[s]["decisions"]] == expected
        assert parallel[s] == sequential[s]
        assert parallel[s]["held_out"]["updates"] == 0


def test_no_cross_space_interference(inputs, paired):
    orders, schema = inputs
    changed = deepcopy(orders)
    for order in changed:
        order["upsell"]["evidence"]["missing"] = True
    result = replay_arm(changed, schema, "fan_out")
    assert paired[0]["upsell"]["revision"] > 0 and result["upsell"]["revision"] == 0
    for s in ("parts", "dispatch"):
        assert result[s] == paired[0][s]


def test_aggregate_accuracy(paired):
    reports = list(paired[0].values())
    rows = [r for report in reports for r in report["decisions"]]
    assert summary([r["total"] for r in reports])["accuracy"] == sum(
        r["correct"] for r in rows
    ) / len(rows)
    common = dict(matches=0, verified=0, updates=0, unsupported=0)
    assert (
        summary([dict(common, n=1, correct=1), dict(common, n=3, correct=0)])[
            "accuracy"
        ]
        == 0.25
    )


def test_gate_state_per_space(inputs):
    orders, schema = inputs
    spaces = {s: Space(s, "fan_out", schema[s]) for s in SPACES}
    for i in range(25):
        case = deepcopy(orders[i]["upsell"])
        case["category"] = "brake_service"
        space = spaces["upsell"]
        space.issue(case, i)
        _, _, _, receipt = space.pending[0]
        case["evaluation"]["outcome_by_action"][receipt.action]["scope_match"] = True
        case["evidence"] = dict(missing=False, cancelled=False)
        space.mature(case["maturity_time"], True)
        revision = space.arm.updates
        space.resolve(case, receipt, i, True)
        assert space.arm.updates == revision
    assert spaces["upsell"].arm.gate("brake_service")["state"] == "open"
    for s in ("dispatch", "parts"):
        assert all(
            spaces[s].arm.gate(c)["state"] == "closed" for c in spaces[s].arm.categories
        )


def test_score_before_learn(inputs, monkeypatch):
    orders, schema = inputs
    scored = set()
    original = Arm.score

    def record(self, case):
        receipt = original(self, case)
        scored.add(receipt.case_id)
        return receipt

    monkeypatch.setattr(Arm, "score", record)

    class Guard(dict):
        def __getitem__(self, key):
            if key in ("evaluation", "evidence"):
                assert {self["case_id"], *self["cross_space_case_ids"]} <= scored
            return super().__getitem__(key)

    guarded: list[dict[str, Row]] = [{s: Guard(c) for s, c in order.items()} for order in orders[:25]]
    for group in guarded:
        for c in group.values():
            c["maturity_time"] = "2028-01-01T00:00:00Z"
    result = replay_arm(guarded, schema, "fan_out")
    assert all(r["revision"] == r["total"]["verified"] == 0 for r in result.values())


def test_partial_delivery_retries_only_unacknowledged(inputs, monkeypatch):
    orders, schema = inputs
    spaces = [Space(s, "fan_out", schema[s]) for s in SPACES]
    for space in spaces:
        space.issue(orders[0][space.name], 0)
    attempts = []
    original = Space.resolve

    def resolve(self, *args):
        attempts.append(self.name)
        if self.name == "dispatch" and attempts.count("dispatch") == 1:
            raise TimeoutError("transient delivery failure")
        original(self, *args)

    monkeypatch.setattr(Space, "resolve", resolve)
    deliver_due(spaces, None, True)
    assert attempts == ["upsell", "dispatch", "parts", "dispatch"]
    assert all(len(space.delivered) == 1 and not space.pending for space in spaces)
