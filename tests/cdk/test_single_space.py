"""Behavioral checks for chronological, independently gated paired replay."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from experiments.cdk.replay import Arm, recovery, replay

ROOT = Path(__file__).resolve().parents[2] / "fixtures/cdk"
SCHEMA = json.loads((ROOT / "schema.json").read_bytes())["surfaces"]["aiva"]
A, B = SCHEMA["actions"][:2]


def stream(n=200):
    cases = []
    for i in range(n):
        date = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)
        # A supported success pulls A toward the low cluster; B stays closer to high inputs.
        label = B if i % 2 else A
        cases.append(
            dict(
                case_id=str(i),
                category="express_maintenance",
                allowed_actions=[A, B],
                occurrence_time=date.isoformat(),
                maturity_time=(date + timedelta(hours=12)).isoformat(),
                factors=[0.9 if i % 2 else 0.1] * 6,
                environment={"holiday_period": 0},
                evidence=dict(missing=False, cancelled=False),
                evaluation=dict(
                    correct_action=label,
                    outcome_by_action={a: dict(showed=a == label) for a in (A, B)},
                ),
            )
        )
    return dict(experiment="EX-1", dealer="test", cases=cases)


def test_score_before_learn(monkeypatch):
    seen = []
    original = Arm.score

    def observe(self, case):
        result = original(self, case)
        seen.append((self.name, case["case_id"]))
        return result

    monkeypatch.setattr(Arm, "score", observe)

    class Guard(dict):
        def __getitem__(self, key):
            if key in ("evidence", "evaluation"):
                assert all(
                    (name, self["case_id"]) in seen for name in ("learning", "frozen")
                )
            return super().__getitem__(key)

    data = stream()
    data["cases"] = [Guard(c) for c in reversed(data["cases"])]
    replay(data, SCHEMA, 21)
    assert [i for n, i in seen if n == "learning"] == [str(i) for i in range(200)]


def test_frozen_baseline_immutable():
    arm = Arm("frozen", SCHEMA)
    before = arm.scorer.mu.copy()
    for case in stream()["cases"]:
        arm.verify(arm.score(case), True)
    assert arm.gate("express_maintenance")["state"] == "open"
    assert np.array_equal(arm.scorer.mu, before)
    assert arm.updates == arm.scorer.decision_count == 0


def test_paired_improvement():
    arms = replay(stream(), SCHEMA, 21)["arms"]
    assert arms["learning"]["total"]["accuracy"] > arms["frozen"]["total"]["accuracy"]
    assert (
        arms["learning"]["changed_coordinates"]
        and not arms["frozen"]["changed_coordinates"]
    )


def test_thin_evidence_gate_closure():
    data = stream(100)
    for case in data["cases"][10:]:
        case["evidence"]["missing"] = True
    arm = replay(data, SCHEMA, 21)["arms"]["learning"]
    assert arm["updates"] == 0
    gate = arm["windows"][-1]["gate"]["express_maintenance"]
    assert gate["state"] == "closed" and gate["verified"] == 10


def test_rooftop_differences():
    results = []
    for dealer in ("honda_dallas", "bmw_scottsdale"):
        data = json.loads((ROOT / dealer / "EX-1.json").read_bytes())
        stats = replay(data, SCHEMA, 21)["arms"]["frozen"]
        assert sum(r["n"] for r in stats["categories"].values()) == 1000
        results.append(stats["categories"]["transmission_service"]["n"])
    assert results[1] > results[0]


def test_label_maturity():
    data = stream()
    for case in data["cases"]:
        case["maturity_time"] = "2027-01-01T00:00:00+00:00"
    arm = replay(data, SCHEMA, 21)["arms"]["learning"]
    assert all(
        w["updates"] == 0 and w["gate"]["express_maintenance"]["verified"] == 0
        for w in arm["windows"]
    )
    assert arm["updates"] > 0


def test_recovery_censoring():
    assert recovery([1] * 149, [1] * 50)["censored"]
    assert recovery([1] * 150, [1] * 50)["decisions"] == 150
    data = stream()
    data["experiment"] = "EX-8"
    for i in [60, 61, 160, 161]:
        data["cases"][i]["environment"]["holiday_period"] = 1
    result = replay(data, SCHEMA, 21)
    assert len(result["breaks"]) == 2
    for period in result["breaks"]:
        assert period["fresh_prior"]["censored"] and period["continued"]["censored"]
        assert period["continued_over_fresh_ratio"] is None
