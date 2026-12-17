"""Read-only decision replay and policy-trial contracts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from jm_hosted.models import SpaceCreate
from jm_hosted.scoring.counterfactual import CounterfactualEngine
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_factors
from jm_hosted.scoring.oracle import Decision


def _fixture(count: int = 30) -> tuple[SpaceCreate, Any, list[Decision], dict]:
    config = SpaceCreate(name="trials", categories=["routine", "recall"],
                         actions=["approve", "escalate"], factors=["risk"], oracle_policy="test")
    scorer = build_scorer(config)
    scorer.mu[0, 0] = [.7]
    scorer.mu[0, 1] = [.3]
    scorer.mu[1, 0] = [.65]
    scorer.mu[1, 1] = [.35]
    decisions: list[Decision] = []
    outcomes: dict = {}
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for index in range(count):
        category = config.categories[index % len(config.categories)]
        factors = (0.8 if index % 3 == 0 else 0.2,)
        action = score_factors(scorer, np.asarray(factors), config.categories.index(category))[0].action
        receipt = uuid4()
        decisions.append(Decision("tenant-a", uuid4(), receipt, f"case-{index}",
                                  now + timedelta(minutes=index), category, factors, action,
                                  action, .8))
        outcomes[receipt] = "escalate" if index % 3 == 0 else action
    return config, scorer, decisions, outcomes


def _engine(count: int = 30) -> tuple[CounterfactualEngine, Any]:
    config, scorer, decisions, outcomes = _fixture(count)
    return CounterfactualEngine(config, scorer, decisions, outcomes), scorer


def test_no_override_is_identical_to_original() -> None:
    engine, _ = _engine()
    result = engine.replay(uuid4(), {})
    assert result.recommendations_changed == 0
    assert result.accuracy_delta_pp == 0
    assert result.accuracy_original == result.accuracy_override


def test_higher_penalty_ratio_reduces_risky_recommendations() -> None:
    engine, _ = _engine()
    result = engine.replay(uuid4(), {"penalty_ratio": 10.0})
    assert result.recommendations_changed > 0
    assert result.costly_misses_prevented > 0


def test_lower_gate_threshold_allows_earlier_replay_learning() -> None:
    engine, _ = _engine()
    strict = engine.replay(uuid4(), {"gate_threshold": 1.0, "gate_min_verified": 20,
                                     "action_weights": {"approve": .01}})
    open_gate = engine.replay(uuid4(), {"gate_threshold": 0.0, "gate_min_verified": 0,
                                       "action_weights": {"approve": .01}})
    assert open_gate.recommendations_changed >= strict.recommendations_changed


def test_action_weights_shift_recommendation_distribution() -> None:
    engine, _ = _engine()
    result = engine.replay(uuid4(), {"action_weights": {"approve": .01, "escalate": 2.0}})
    assert result.recommendations_changed > 0
    assert all(item.override_action == "escalate" for item in result.changed_decisions[:3])


def test_freeze_category_leaves_that_category_unchanged() -> None:
    engine, _ = _engine()
    result = engine.replay(uuid4(), {"action_weights": {"approve": .01}, "freeze_categories": ["routine"]})
    assert all(item.category != "routine" for item in result.changed_decisions)
    assert any(item.category == "recall" for item in result.changed_decisions)


def test_original_scorer_is_unchanged_after_replay() -> None:
    engine, scorer = _engine()
    centroids = scorer.mu.copy()
    counters = (scorer.decision_count, dict(scorer._verified_count), dict(scorer._correct_count))
    engine.replay(uuid4(), {"gate_min_verified": 0, "action_weights": {"approve": .01}})
    np.testing.assert_array_equal(scorer.mu, centroids)
    assert (scorer.decision_count, scorer._verified_count, scorer._correct_count) == counters


def test_window_size_only_replays_last_n_decisions() -> None:
    engine, _ = _engine(40)
    result = engine.replay(uuid4(), {}, decision_window=7)
    assert result.window_size == 7
    assert result.decisions_replayed == 7


def test_compare_policies_share_window() -> None:
    engine, _ = _engine(12)
    policies: list[dict[str, Any]] = [{}, {"penalty_ratio": 8.0}]
    results = [engine.replay(uuid4(), policy, decision_window=5) for policy in policies]
    assert [item.window_size for item in results] == [5, 5]
    assert [item.decisions_replayed for item in results] == [5, 5]


def test_empty_history_returns_zero_replay() -> None:
    config, scorer, _, _ = _fixture(0)
    result = CounterfactualEngine(config, scorer, [], {}).replay(uuid4(), {"penalty_ratio": 5.0})
    assert result.decisions_replayed == 0
    assert result.decisions_with_outcomes == 0
    assert result.accuracy_original == result.accuracy_override == 0


def test_per_category_comparison_counts_sum_to_total() -> None:
    engine, _ = _engine()
    result = engine.replay(uuid4(), {"action_weights": {"approve": .01}})
    assert sum(item.decisions_with_outcomes for item in result.per_category_comparison) == result.decisions_with_outcomes


def test_counterfactual_endpoint_and_compare_use_tenant_scope(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "counterfactual", "categories": ["routine"], "actions": ["approve", "escalate"],
        "factors": ["risk"], "oracle_policy": "fixture",
    }).json()["id"]
    single = client.post(f"/v1/spaces/{space}/counterfactual", headers=headers,
                         json={"policy_override": {}, "decision_window": 10})
    assert single.status_code == 200 and single.json()["decisions_replayed"] == 0
    compared = client.post(f"/v1/spaces/{space}/counterfactual/compare", headers=headers, json={
        "policies": [{"name": "base", "overrides": {}}, {"name": "safe", "overrides": {"penalty_ratio": 8}}],
        "decision_window": 10,
    })
    assert compared.status_code == 200 and len(compared.json()) == 2
    assert [item["name"] for item in compared.json()] == ["base", "safe"]
    denied = client.post(f"/v1/spaces/{space}/counterfactual", headers={"X-API-Key": "demo-owner-b"}, json={})
    assert denied.status_code == 404


def test_invalid_policy_is_rejected(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "counterfactual-invalid", "categories": ["routine"], "actions": ["approve", "escalate"],
        "factors": ["risk"], "oracle_policy": "fixture",
    }).json()["id"]
    response = client.post(f"/v1/spaces/{space}/counterfactual", headers=headers,
                           json={"policy_override": {"not_a_policy": 1}})
    assert response.status_code == 422


def test_inspection_includes_changed_decisions_without_labels() -> None:
    config, scorer, decisions, _ = _fixture()
    trial = CounterfactualEngine(config, scorer, decisions, {})
    result = trial.replay(uuid4(), {"action_weights": {"approve": 0}})
    assert result.recommendations_changed > 0 and result.decisions_with_outcomes == 0
    assert result.changed_decisions and all(item.actual_outcome is None for item in result.changed_decisions)
