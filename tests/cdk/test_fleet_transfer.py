import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from experiments.cdk.fleet_transfer import (
    ROOT,
    SOURCES,
    aggregate,
    fresh,
    target_replay,
    train_sources,
)

BASE = ROOT / "fixtures/cdk"
SCHEMA = json.loads((BASE / "schema.json").read_bytes())["surfaces"]["aiva"]


def test_centroid_aggregation():
    reversed_axes = {
        k: list(reversed(SCHEMA[k])) for k in ("actions", "categories", "factors")
    }
    a, b = fresh(SCHEMA), fresh(reversed_axes)
    a.scorer.mu[0, 1, 0] = 0.9
    b.scorer.mu[-1, -2, -1] = 0.7
    a.scorer.counts[0, 1] = 10
    b.scorer.counts[-1, -2] = 100
    a.scorer.mu[1, 0, 0] = 0.1
    a.scorer.counts[1, 0] = 1
    prior, coverage = aggregate([a, b], SCHEMA)
    assert prior[0, 1, 0] == pytest.approx(0.8)
    assert prior[1, 0, 0] == pytest.approx(0.3)
    assert prior[0, 0, 0] == 0.5
    assert (coverage[0, 1] == 2).all() and (coverage[1, 0] == 1).all()


def test_transferred_initialization():
    source = fresh(SCHEMA)
    source.scorer.update(np.ones(len(source.factors)), 0, 0, correct=True)
    prior, _ = aggregate([source], SCHEMA)
    arm = fresh(SCHEMA, prior)
    np.testing.assert_array_equal(arm.scorer.mu, prior)
    assert not np.shares_memory(prior, arm.scorer.mu)
    assert not arm.scorer.counts.any() and arm.scorer.decision_count == arm.updates == 0
    assert all(
        arm.gate(c)["issued"] == 0 and arm.gate(c)["state"] == "closed"
        for c in arm.categories
    )


def test_cold_start_baseline():
    arm = fresh(SCHEMA)
    assert (arm.scorer.mu == 0.5).all()
    assert arm.scorer.mu.shape == tuple(
        len(SCHEMA[k]) for k in ("categories", "actions", "factors")
    )
    assert not arm.scorer.counts.any()


def test_faster_gate_opening():
    # Positive control: B succeeds from the start, A only after 25 decisions.
    target = json.loads((BASE / "new_toyota/EX-6.json").read_bytes())
    a, b = SCHEMA["actions"][:2]
    origin = datetime(2026, 1, 1, tzinfo=timezone.utc)
    cases = []
    for i, template in enumerate(target["cases"][:80]):
        c = deepcopy(template)
        now = origin + timedelta(days=i)
        c.update(
            category=SCHEMA["categories"][0],
            factors=[0.9] * len(SCHEMA["factors"]),
            allowed_actions=[a, b],
            occurrence_time=now.isoformat(),
            maturity_time=(now + timedelta(hours=1)).isoformat(),
            evidence=dict(missing=False, cancelled=False),
            evaluation=dict(
                correct_action=b,
                outcome_by_action={a: dict(showed=i >= 25), b: dict(showed=True)},
            ),
        )
        cases.append(c)
    prior = fresh(SCHEMA).scorer.mu.copy()
    prior[:, 1, :] = 0.9
    result = target_replay(
        SCHEMA, {"transferred": prior, "cold": None}, dict(target, cases=cases)
    )
    transferred, cold = (result["arms"][k] for k in ("transferred", "cold"))
    assert transferred["first_gate_open"] == 20 < cold["first_gate_open"]
    assert (
        transferred["checkpoints"][0]["accuracy"] == 1
        and cold["checkpoints"][0]["accuracy"] == 0
    )
    for arm in (transferred, cold):
        assert arm["checkpoints"][-1]["gate"][SCHEMA["categories"][0]]["issued"] == 64
        assert arm["checkpoints"][0]["gate"][SCHEMA["categories"][0]]["issued"] == 0
    assert set(result["local_ids"]).isdisjoint(result["panel_ids"])


def test_held_out_isolation():
    sources = {d: json.loads((BASE / d / "EX-6.json").read_bytes()) for d in SOURCES}
    target = json.loads((BASE / "new_toyota/EX-6.json").read_bytes())
    with pytest.raises(ValueError, match="four source"):
        train_sources(dict(sources, new_toyota=target), SCHEMA, False)
    contaminated = dict(sources)
    contaminated["honda_dallas"] = dict(sources["honda_dallas"], cases=target["cases"])
    with pytest.raises(ValueError, match="transfer role"):
        train_sources(contaminated, SCHEMA, False)
    _, matched = train_sources(sources, SCHEMA, False)
    _, mismatch = train_sources(sources, SCHEMA, True)
    assert matched["rural_chevy"]["n"] == 135 and mismatch["rural_chevy"]["n"] == 45
    assert all(matched[d] == mismatch[d] for d in SOURCES if d != "rural_chevy")
