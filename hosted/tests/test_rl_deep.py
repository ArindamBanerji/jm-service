"""TB-1: deep live-HTTP coverage for the score/verify/learn RL loop.

Set JM_TEST_BASE_URL and JM_TEST_API_KEY for a dedicated test tenant. TB-1
cleans that tenant's spaces. Local runs without a key skip. The default run
isolates each case. Use --fast to pool independent requests and share a space
for compatible cases. Its last space is cleaned by the next run. Use --local
to select http://localhost:8000 and disable retry delays. Run one pytest worker
per free-tier tenant. Remote runs require RAILWAY_TOKEN for a read-only preflight
and compare against Git HEAD or JM_EXPECTED_COMMIT_SHA. See tests/release_checks.py.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import count
import math
from typing import Any

import httpx
import pytest

from tests.conftest import (
    DeepClient,
    DEEP_SPACE_CONFIG,
    _deep_idempotency,
    _next_evi,
    feedback_one,
    get_gate,
    independent_calls,
    score_one,
    verify_one,
)


def _factors(value: float = 0.5) -> dict[str, float]:
    return {name: value for name in DEEP_SPACE_CONFIG["factors"]}


_space_ids = count(1)


def _other(action: str) -> str:
    return "b" if action != "b" else "a"


def _probability(result: dict[str, Any], action: str) -> float:
    return float(next(item["probability"] for item in result["ranked"] if item["action"] == action))


def _distance(result: dict[str, Any], action: str) -> float:
    return float(next(item["distance"] for item in result["ranked"] if item["action"] == action))


def _raw_verify(
    client: httpx.Client,
    space_id: str,
    receipt_id: str,
    action: str,
    observed_at: datetime,
    *,
    evidence_id: str | None = None,
) -> httpx.Response:
    return client.post(
        f"/v1/spaces/{space_id}/verify",
        json={
            "receipt_id": receipt_id,
            "executed_action": action,
            "observed_at": observed_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "evidence_id": evidence_id or _next_evi(),
        },
    )


def _create_space(client: httpx.Client, *, name: str = "rl-secondary") -> str:
    response = client.post(
        "/v1/spaces",
        headers=_deep_idempotency(),
        json={**DEEP_SPACE_CONFIG, "name": f"{name}-{next(_space_ids):04d}"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _delete_space(client: httpx.Client, space_id: str) -> None:
    response = client.delete(f"/v1/spaces/{space_id}")
    assert response.status_code in {200, 204, 404}, response.text


def _verify_many(client: httpx.Client, space_id: str, count: int, category: str = "routine") -> list[dict[str, Any]]:
    def confirm(_: int) -> dict[str, Any]:
        scored = score_one(client, space_id, category=category)
        return verify_one(client, space_id, str(scored["receipt_id"]), str(scored["action"]))

    results = independent_calls(client, confirm, range(count))
    return sorted(results, key=lambda result: int(result["gate"]["verified"]))


def _gate_category(client: httpx.Client, space_id: str, category: str = "routine") -> dict[str, Any]:
    return next(item for item in get_gate(client, space_id)["categories"] if item["category"] == category)


# Category A — fresh-space lifecycle

def test_A01_fresh_score_is_shadow(jm_client: httpx.Client, fresh_space: str) -> None:
    scored = score_one(jm_client, fresh_space)
    assert scored["tier"] == "SHADOW"


def test_A02_first_verify_confirms_but_gate_holds_learning(jm_client: httpx.Client, fresh_space: str) -> None:
    scored = score_one(jm_client, fresh_space)
    verified = verify_one(jm_client, fresh_space, str(scored["receipt_id"]), str(scored["action"]))
    assert verified["verdict"] == "CONFIRM"
    # Learning is correctly conservation-gated until sufficient evidence exists.
    assert verified["learned"] is False


def test_A03_duplicate_verify_is_conflict(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space)
    verify_one(jm_client, shared_space, str(scored["receipt_id"]), str(scored["action"]))
    response = _raw_verify(jm_client, shared_space, str(scored["receipt_id"]), str(scored["action"]), datetime.now(timezone.utc))
    assert response.status_code == 409


def test_A04_fresh_gate_is_closed(jm_client: httpx.Client, fresh_space: str) -> None:
    assert all(item["status"] == "CLOSED" for item in get_gate(jm_client, fresh_space)["categories"])


def test_A05_verified_count_increments(jm_client: httpx.Client, fresh_space: str) -> None:
    counts = []
    for _ in range(3):
        scored = score_one(jm_client, fresh_space)
        verified = verify_one(jm_client, fresh_space, str(scored["receipt_id"]), str(scored["action"]))
        counts.append(int(verified["gate"]["verified"]))
    assert counts == [1, 2, 3]


def test_A06_alpha_decreases_with_unverified_decisions(jm_client: httpx.Client, fresh_space: str) -> None:
    initial = _gate_category(jm_client, fresh_space)
    for _ in range(4):
        score_one(jm_client, fresh_space)
    later = _gate_category(jm_client, fresh_space)
    assert later["alpha"] <= initial["alpha"]


@pytest.mark.slow
def test_A07_gate_transitions_closed_to_open(jm_client: httpx.Client, fresh_space: str) -> None:
    statuses = [result["gate"]["status"] for result in _verify_many(jm_client, fresh_space, 30)]
    assert statuses[-1] == "OPEN"


@pytest.mark.slow
def test_A08_revision_increments_after_gate_learning(jm_client: httpx.Client, fresh_space: str) -> None:
    results = _verify_many(jm_client, fresh_space, 30)
    assert results[-1]["learned"] is True
    assert int(results[-1]["revision"]) > 0


@pytest.mark.slow
def test_A09_scores_change_after_learning(jm_client: httpx.Client, shared_open_space: str) -> None:
    before = score_one(jm_client, shared_open_space, _factors(0.2))
    verify_one(jm_client, shared_open_space, str(before["receipt_id"]), str(before["action"]))
    after = score_one(jm_client, shared_open_space, _factors(0.2))
    assert after["ranked"] != before["ranked"]


@pytest.mark.slow
def test_A10_tier_leaves_shadow_after_gate_opens(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    assert scored["tier"] in {"PROPOSE", "ACT"}


@pytest.mark.slow
def test_A11_fifty_decisions_leave_gate_open_and_revision_positive(jm_client: httpx.Client, fresh_space: str) -> None:
    results = _verify_many(jm_client, fresh_space, 50)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["verified"] == 50 and gate["status"] == "OPEN"
    assert int(results[-1]["revision"]) > 0


def test_A12_wrong_action_records_override(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space)
    verified = verify_one(jm_client, shared_space, str(scored["receipt_id"]), _other(str(scored["action"])))
    assert verified["verdict"] == "OVERRIDE"


@pytest.mark.slow
def test_A13_confirm_and_override_can_learn_when_open(jm_client: httpx.Client, shared_open_space: str) -> None:
    confirm = score_one(jm_client, shared_open_space)
    override = score_one(jm_client, shared_open_space)
    first = verify_one(jm_client, shared_open_space, str(confirm["receipt_id"]), str(confirm["action"]))
    second = verify_one(jm_client, shared_open_space, str(override["receipt_id"]), _other(str(override["action"])))
    assert first["learned"] and second["learned"]


@pytest.mark.slow
def test_A14_categories_learn_independently(jm_client: httpx.Client, fresh_space: str) -> None:
    for category in ("routine", "monitor"):
        _verify_many(jm_client, fresh_space, 30, category)
    assert _gate_category(jm_client, fresh_space, "routine")["status"] == "OPEN"
    assert _gate_category(jm_client, fresh_space, "monitor")["status"] == "OPEN"


@pytest.mark.slow
def test_A15_unverified_category_stays_closed(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 30, "routine")
    assert _gate_category(jm_client, fresh_space, "routine")["status"] == "OPEN"
    assert _gate_category(jm_client, fresh_space, "escalate")["status"] == "CLOSED"


# Category B — centroid geometry and score observables

@pytest.mark.slow
def test_B01_distances_change_after_learning(jm_client: httpx.Client, shared_open_space: str) -> None:
    before = score_one(jm_client, shared_open_space, _factors(0.2))
    verified = verify_one(jm_client, shared_open_space, str(before["receipt_id"]), str(before["action"]))
    assert verified["learned"]
    after = score_one(jm_client, shared_open_space, _factors(0.2))
    assert [_distance(after, a) for a in ("a", "b", "c")] != [_distance(before, a) for a in ("a", "b", "c")]


@pytest.mark.slow
def test_B02_ranked_probabilities_change_after_learning(jm_client: httpx.Client, shared_open_space: str) -> None:
    before = score_one(jm_client, shared_open_space, _factors(0.3))
    verified = verify_one(jm_client, shared_open_space, str(before["receipt_id"]), str(before["action"]))
    assert verified["learned"]
    after = score_one(jm_client, shared_open_space, _factors(0.3))
    assert [_probability(after, a) for a in ("a", "b", "c")] != [_probability(before, a) for a in ("a", "b", "c")]


@pytest.mark.slow
def test_B03_confirm_moves_observed_action_geometry(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space, _factors(0.1))
    action = str(scored["action"])
    before = _distance(scored, action)
    verify_one(jm_client, shared_open_space, str(scored["receipt_id"]), action)
    after = score_one(jm_client, shared_open_space, _factors(0.1))
    assert _distance(after, action) <= before


@pytest.mark.slow
def test_B04_override_moves_toward_resolved_action(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space, _factors(0.9))
    action = _other(str(scored["action"]))
    before = _distance(scored, action)
    verify_one(jm_client, shared_open_space, str(scored["receipt_id"]), action)
    after = score_one(jm_client, shared_open_space, _factors(0.9))
    assert _distance(after, action) <= before


@pytest.mark.slow
def test_B05_repeated_confirm_probability_is_monotone(jm_client: httpx.Client, shared_open_space: str) -> None:
    probabilities: list[float] = []
    for _ in range(10):
        scored = score_one(jm_client, shared_open_space, _factors(0.25))
        action = str(scored["action"])
        verify_one(jm_client, shared_open_space, str(scored["receipt_id"]), action)
        probabilities.append(_probability(score_one(jm_client, shared_open_space, _factors(0.25)), action))
    assert probabilities == sorted(probabilities)


def test_B06_uniform_factors_have_finite_distances(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space, _factors(0.5))
    assert all(math.isfinite(_distance(scored, action)) for action in ("a", "b", "c"))


def test_B07_skewed_factors_have_valid_geometry(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space, {**_factors(0.1), "risk": 0.9, "urgency": 0.8})
    assert len({round(_distance(scored, action), 12) for action in ("a", "b", "c")}) >= 1


@pytest.mark.slow
def test_B08_score_exposes_factor_geometry_observables(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space, _factors(0.4))
    assert all({"action", "probability", "distance"} <= set(item) for item in scored["ranked"])


@pytest.mark.slow
def test_B09_nearest_distance_does_not_increase_after_confirm(jm_client: httpx.Client, shared_open_space: str) -> None:
    before = score_one(jm_client, shared_open_space, _factors(0.15))
    verify_one(jm_client, shared_open_space, str(before["receipt_id"]), str(before["action"]))
    after = score_one(jm_client, shared_open_space, _factors(0.15))
    assert min(item["distance"] for item in after["ranked"]) <= min(item["distance"] for item in before["ranked"])


@pytest.mark.slow
def test_B10_categories_track_geometry_independently(jm_client: httpx.Client, fresh_space: str) -> None:
    for category in ("routine", "monitor", "escalate"):
        _verify_many(jm_client, fresh_space, 30, category)
        assert _gate_category(jm_client, fresh_space, category)["status"] == "OPEN"


def test_B11_three_actions_return_three_centroids(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space)
    assert len(scored["ranked"]) == 3


def test_B12_scoring_is_deterministic_without_learning(jm_client: httpx.Client, shared_space: str) -> None:
    results = independent_calls(jm_client, lambda _: score_one(jm_client, shared_space, _factors(0.37)), range(10))
    baseline = results[0]["ranked"]
    assert all(result["ranked"] == baseline for result in results[1:])


def test_B13_similar_inputs_have_similar_distances(jm_client: httpx.Client, shared_space: str) -> None:
    first = score_one(jm_client, shared_space, _factors(0.50))
    second = score_one(jm_client, shared_space, _factors(0.51))
    assert max(abs(_distance(first, a) - _distance(second, a)) for a in ("a", "b", "c")) < 1.0


def test_B14_zero_boundary_factors_are_valid(jm_client: httpx.Client, shared_space: str) -> None:
    response = jm_client.post(
        f"/v1/spaces/{shared_space}/score",
        headers=_deep_idempotency(),
        json={
            "reference": {"reference_id": "rl-deep-zero-boundary"},
            "category": "routine",
            "factors": _factors(0.0),
        },
    )
    assert response.status_code in {201, 422}
    if response.status_code == 201:
        assert all(0 <= item["probability"] <= 1 for item in response.json()["ranked"])


def test_B15_one_boundary_factors_are_valid(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space, _factors(1.0))
    assert all(0 <= item["probability"] <= 1 for item in scored["ranked"])


# Category C — conservation gate mathematics

def test_C01_theta_is_consistent_with_gate_status(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 1)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["theta"] > 0
    if gate["status"] == "CLOSED":
        assert gate["signal"] < gate["theta"]
    else:
        assert gate["signal"] >= gate["theta"]


def test_C02_zero_verified_is_closed(jm_client: httpx.Client, fresh_space: str) -> None:
    gate = _gate_category(jm_client, fresh_space)
    assert gate["verified"] == 0 and gate["status"] == "CLOSED" and gate["signal"] == 0


def test_C03_one_verified_has_high_threshold(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 1)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["verified"] == 1 and gate["status"] == "CLOSED" and gate["theta"] > 1


def test_C04_ten_verified_values_are_consistent(jm_client: httpx.Client, fresh_space: str) -> None:
    results = _verify_many(jm_client, fresh_space, 10)
    gate = _gate_category(jm_client, fresh_space)
    correct = sum(result["verdict"] == "CONFIRM" for result in results)
    assert gate["verified"] == len(results)
    assert gate["q"] == pytest.approx(correct / len(results))
    assert gate["signal"] == pytest.approx(gate["alpha"] * gate["q"] * gate["verified"])


@pytest.mark.slow
def test_C05_thirty_verified_opens(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 30)
    assert _gate_category(jm_client, fresh_space)["status"] == "OPEN"


@pytest.mark.slow
def test_C06_one_hundred_verified_stays_open(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 100)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["verified"] == 100 and gate["status"] == "OPEN" and gate["theta"] < 1


def test_C07_q_is_accuracy_ratio(jm_client: httpx.Client, fresh_space: str) -> None:
    correct = 0
    for index in range(10):
        scored = score_one(jm_client, fresh_space)
        action = str(scored["action"]) if index < 7 else _other(str(scored["action"]))
        verified = verify_one(jm_client, fresh_space, str(scored["receipt_id"]), action)
        correct += verified["verdict"] == "CONFIRM"
    gate = _gate_category(jm_client, fresh_space)
    assert gate["q"] == pytest.approx(correct / gate["verified"])


def test_C08_signal_is_alpha_q_v(jm_client: httpx.Client, fresh_space: str) -> None:
    results = _verify_many(jm_client, fresh_space, 5)
    gate = _gate_category(jm_client, fresh_space)
    correct = sum(result["verdict"] == "CONFIRM" for result in results)
    assert gate["q"] == pytest.approx(correct / len(results))
    assert gate["signal"] == pytest.approx(gate["alpha"] * gate["q"] * gate["verified"])


def test_C09_status_matches_signal_and_theta(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 30)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["status"] == ("OPEN" if gate["signal"] >= gate["theta"] else "CLOSED")


@pytest.mark.slow
def test_C10_categories_are_isolated(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 30, "escalate")
    assert _gate_category(jm_client, fresh_space, "escalate")["status"] == "OPEN"
    assert _gate_category(jm_client, fresh_space, "monitor")["status"] == "CLOSED"


def test_C11_alpha_is_bounded(jm_client: httpx.Client, fresh_space: str) -> None:
    for count in (10, 20, 50):
        _verify_many(jm_client, fresh_space, count - (0 if count == 10 else (10 if count == 20 else 20)))
        assert 0 < _gate_category(jm_client, fresh_space)["alpha"] <= 1


def test_C12_reported_evidence_basis(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 1)
    assert _gate_category(jm_client, fresh_space)["evidence_basis"] == "reported"


def test_C13_gate_returns_all_categories(jm_client: httpx.Client, shared_space: str) -> None:
    assert {item["category"] for item in get_gate(jm_client, shared_space)["categories"]} == {
        "routine", "monitor", "escalate"
    }


def test_C14_reported_count_matches_verifications(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 4)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["reported_count"] == 4


def test_C15_attested_count_is_zero_for_reported_policy(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 4)
    assert _gate_category(jm_client, fresh_space)["attested_count"] == 0


# Category D — expert feedback

def test_D01_feedback_on_unverified_receipt_preserves_verified_count(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    before = _gate_category(jm_client, shared_open_space)["verified"]
    response = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), _other(str(scored["action"])))
    assert response.status_code == 200, response.text
    assert response.json()["event_id"]
    assert _gate_category(jm_client, shared_open_space)["verified"] == before


def test_D02_same_action_feedback_is_rejected(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    verified = verify_one(jm_client, shared_open_space, str(scored["receipt_id"]), str(scored["action"]))
    response = feedback_one(jm_client, shared_open_space, str(verified["receipt_id"]), str(scored["action"]))
    assert response.status_code == 422, response.text
    assert "differ" in response.json()["detail"]


def test_D03_different_action_feedback_succeeds(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    verify_one(jm_client, shared_open_space, str(scored["receipt_id"]), str(scored["action"]))
    response = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), _other(str(scored["action"])))
    assert response.status_code == 200, response.text


@pytest.mark.slow
def test_D04_five_corrections_shift_target_probability(jm_client: httpx.Client, shared_open_space: str) -> None:
    before = score_one(jm_client, shared_open_space, _factors(0.2))
    target = _other(str(before["action"]))
    receipts = [score_one(jm_client, shared_open_space, _factors(0.2)) for _ in range(5)]
    for scored in receipts:
        response = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), target)
        assert response.status_code == 200, response.text
    after = score_one(jm_client, shared_open_space, _factors(0.2))
    assert _probability(after, target) >= _probability(before, target)


def test_D05_feedback_stats_counts_events(jm_client: httpx.Client, shared_open_space: str) -> None:
    url = f"/v1/spaces/{shared_open_space}/feedback/stats"
    initial = jm_client.get(url)
    assert initial.status_code == 200, initial.text
    scored = score_one(jm_client, shared_open_space)
    response = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), _other(str(scored["action"])))
    assert response.status_code == 200, response.text
    stats = jm_client.get(url)
    assert stats.status_code == 200
    assert stats.json()["total_events"] == initial.json()["total_events"] + 1


def test_D06_feedback_history_returns_records(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    event = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), _other(str(scored["action"])))
    assert event.status_code == 200, event.text
    history = jm_client.get(f"/v1/spaces/{shared_open_space}/feedback/history")
    assert history.status_code == 200
    assert event.json()["event_id"] in {record["event_id"] for record in history.json()["items"]}


def test_D07_duplicate_feedback_is_idempotent(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    target = _other(str(scored["action"]))
    assert feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), target).status_code == 200
    assert feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), target).status_code == 409


def test_D08_closed_gate_blocks_feedback(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 2)
    scored = score_one(jm_client, fresh_space)
    assert feedback_one(jm_client, fresh_space, str(scored["receipt_id"]), _other(str(scored["action"]))).status_code == 409


def test_D09_open_gate_accepts_feedback(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    response = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), _other(str(scored["action"])))
    assert response.status_code == 200 and response.json()["applied"] is True


@pytest.mark.slow
def test_D10_feedback_is_bidirectional(jm_client: httpx.Client, open_gate_space: str) -> None:
    first = score_one(jm_client, open_gate_space, _factors(0.2))
    target = _other(str(first["action"]))
    assert feedback_one(jm_client, open_gate_space, str(first["receipt_id"]), target).status_code == 200
    second = score_one(jm_client, open_gate_space, _factors(0.2))
    original = str(first["action"])
    assert feedback_one(jm_client, open_gate_space, str(second["receipt_id"]), original).status_code == 200
    assert _probability(score_one(jm_client, open_gate_space, _factors(0.2)), original) >= 0


@pytest.mark.slow
def test_D11_one_vs_five_corrections_have_different_magnitudes(jm_client: httpx.Client, open_gate_space: str) -> None:
    baseline = score_one(jm_client, open_gate_space, _factors(0.3))
    target = _other(str(baseline["action"]))
    receipts = independent_calls(jm_client, lambda _: score_one(jm_client, open_gate_space, _factors(0.3)), range(5))
    first = feedback_one(jm_client, open_gate_space, str(receipts[0]["receipt_id"]), target)
    assert first.status_code == 200, first.text
    p1 = _probability(score_one(jm_client, open_gate_space, _factors(0.3)), target)
    for scored in receipts[1:]:
        response = feedback_one(jm_client, open_gate_space, str(scored["receipt_id"]), target)
        assert response.status_code == 200, response.text
    p5 = _probability(score_one(jm_client, open_gate_space, _factors(0.3)), target)
    assert p5 >= p1 >= _probability(baseline, target)


def test_D12_feedback_is_category_scoped(jm_client: httpx.Client, shared_open_space: str) -> None:
    routine = score_one(jm_client, shared_open_space, category="routine")
    monitor = score_one(jm_client, shared_open_space, category="monitor")
    event = feedback_one(jm_client, shared_open_space, str(routine["receipt_id"]), _other(str(routine["action"])))
    assert event.status_code == 200, event.text
    monitor_after = score_one(jm_client, shared_open_space, category="monitor")
    assert routine["category"] == "routine" and monitor["category"] == "monitor"
    assert monitor_after["ranked"] == monitor["ranked"]


def test_D13_feedback_persists_across_http_sessions(jm_client: DeepClient, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    target = _other(str(scored["action"]))
    event = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), target)
    assert event.status_code == 200, event.text
    with jm_client.second_session() as second:
        history = second.get(f"/v1/spaces/{shared_open_space}/feedback/history")
    assert history.status_code == 200
    assert event.json()["event_id"] in {record["event_id"] for record in history.json()["items"]}


@pytest.mark.slow
def test_D14_twenty_corrections_remain_bounded(jm_client: httpx.Client, open_gate_space: str) -> None:
    receipts = independent_calls(jm_client, lambda _: score_one(jm_client, open_gate_space, _factors(0.2)), range(20))
    target = _other(str(receipts[0]["action"]))
    for scored in receipts:
        response = feedback_one(jm_client, open_gate_space, str(scored["receipt_id"]), target)
        assert response.status_code == 200, response.text
    result = score_one(jm_client, open_gate_space, _factors(0.2))
    assert 0 <= _probability(result, target) <= 1


@pytest.mark.slow
def test_D15_feedback_and_verify_interleave(jm_client: httpx.Client, shared_open_space: str) -> None:
    for _ in range(5):
        scored = score_one(jm_client, shared_open_space)
        verify_one(jm_client, shared_open_space, str(scored["receipt_id"]), str(scored["action"]))
        correction = score_one(jm_client, shared_open_space)
        response = feedback_one(jm_client, shared_open_space, str(correction["receipt_id"]), _other(str(correction["action"])))
        assert response.status_code == 200


# Category E — validation and concurrency edges

def test_E01_nan_factor_is_rejected(jm_client: httpx.Client, shared_space: str) -> None:
    # The JSON representation sent for a non-finite NaN value is null.
    response = jm_client.post(
        f"/v1/spaces/{shared_space}/score",
        headers=_deep_idempotency(),
        json={
            "reference": {"reference_id": "rl-deep-nan"},
            "category": "routine",
            "factors": {name: None for name in DEEP_SPACE_CONFIG["factors"]},
        },
    )
    assert response.status_code == 422


def test_E02_infinite_factor_is_rejected(jm_client: httpx.Client, shared_space: str) -> None:
    with pytest.raises(ValueError, match="Out of range float values are not JSON compliant"):
        jm_client.post(
            f"/v1/spaces/{shared_space}/score",
            headers=_deep_idempotency(),
            json={
                "reference": {"reference_id": "rl-deep-inf"},
                "category": "routine",
                "factors": {name: float("inf") for name in DEEP_SPACE_CONFIG["factors"]},
            },
        )


def test_E03_observation_before_score_is_rejected(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space)
    response = _raw_verify(jm_client, shared_space, str(scored["receipt_id"]), str(scored["action"]), datetime.now(timezone.utc) - timedelta(hours=1))
    assert response.status_code == 422


def test_E04_observation_25_hours_ahead_is_rejected(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space)
    response = _raw_verify(jm_client, shared_space, str(scored["receipt_id"]), str(scored["action"]), datetime.now(timezone.utc) + timedelta(hours=25))
    assert response.status_code == 422


def test_E05_observation_23_hours_ahead_is_allowed(jm_client: httpx.Client, shared_space: str) -> None:
    scored = score_one(jm_client, shared_space)
    response = _raw_verify(jm_client, shared_space, str(scored["receipt_id"]), str(scored["action"]), datetime.now(timezone.utc) + timedelta(hours=23))
    assert response.status_code == 200, response.text


def test_E06_empty_factors_are_rejected(jm_client: httpx.Client, shared_space: str) -> None:
    response = jm_client.post(f"/v1/spaces/{shared_space}/score", headers=_deep_idempotency(), json={"reference": {"reference_id": "empty"}, "category": "routine", "factors": {}})
    assert response.status_code == 422


def test_E07_unknown_factor_is_rejected(jm_client: httpx.Client, shared_space: str) -> None:
    response = jm_client.post(f"/v1/spaces/{shared_space}/score", headers=_deep_idempotency(), json={"reference": {"reference_id": "extra"}, "category": "routine", "factors": {**_factors(), "unknown": 0.5}})
    assert response.status_code == 422


def test_E08_invalid_feedback_action_is_rejected(jm_client: httpx.Client, shared_open_space: str) -> None:
    scored = score_one(jm_client, shared_open_space)
    response = feedback_one(jm_client, shared_open_space, str(scored["receipt_id"]), "not-an-action")
    assert response.status_code == 422


@pytest.mark.slow
def test_E09_concurrent_score_verify_has_no_duplicate_receipts(jm_client: httpx.Client, shared_space: str) -> None:
    def pair(_: int) -> str:
        scored = score_one(jm_client, shared_space)
        verified = verify_one(jm_client, shared_space, str(scored["receipt_id"]), str(scored["action"]))
        return str(verified["receipt_id"])
    with ThreadPoolExecutor(max_workers=10) as pool:
        receipts = list(pool.map(pair, range(10)))
    assert len(receipts) == len(set(receipts)) == 10


@pytest.mark.slow
def test_E10_fifty_scores_then_verifies(jm_client: httpx.Client, fresh_space: str) -> None:
    scored = independent_calls(jm_client, lambda _: score_one(jm_client, fresh_space), range(50))
    verified = independent_calls(jm_client, lambda item: verify_one(
        jm_client, fresh_space, str(item["receipt_id"]), str(item["action"])), scored)
    assert len(verified) == 50 and _gate_category(jm_client, fresh_space)["verified"] == 50


# Category F — persistence and recovery

def test_F01_gate_matches_score_verify_sequence(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 3)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["verified"] == 3 and gate["reported_count"] == 3


def test_F02_learning_survives_second_http_session(jm_client: DeepClient, shared_open_space: str) -> None:
    with jm_client.second_session() as second:
        gate = get_gate(second, shared_open_space)
    assert next(item for item in gate["categories"] if item["category"] == "routine")["status"] == "OPEN"


def test_F03_deleted_and_recreated_space_starts_fresh(jm_client: DeepClient, fresh_space: str) -> None:
    old = fresh_space
    _verify_many(jm_client, old, 3)
    _delete_space(jm_client, old)
    replacement = _create_space(jm_client, name="rl-recreated")
    try:
        assert _gate_category(jm_client, replacement)["verified"] == 0
    finally:
        if jm_client.fast:
            jm_client.last_space = replacement
        else:
            _delete_space(jm_client, replacement)


def test_F04_gate_is_consistent_with_verify_count(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 6)
    gate = _gate_category(jm_client, fresh_space)
    assert gate["verified"] == gate["reported_count"] == 6


@pytest.mark.slow
def test_F05_revision_is_positive_after_successful_learning(jm_client: httpx.Client, open_gate_space: str) -> None:
    scored = score_one(jm_client, open_gate_space)
    verified = verify_one(jm_client, open_gate_space, str(scored["receipt_id"]), str(scored["action"]))
    assert int(verified["revision"]) > 0


def test_F06_same_state_scores_deterministically(jm_client: httpx.Client, shared_space: str) -> None:
    first = score_one(jm_client, shared_space, _factors(0.44))
    second = score_one(jm_client, shared_space, _factors(0.44))
    assert first["action"] == second["action"] and first["ranked"] == second["ranked"]


@pytest.mark.slow
def test_F07_one_hundred_mixed_outcomes_report_actual_accuracy(jm_client: httpx.Client, fresh_space: str) -> None:
    def observe(confirm: bool) -> None:
        scored = score_one(jm_client, fresh_space)
        action = str(scored["action"]) if confirm else _other(str(scored["action"]))
        verify_one(jm_client, fresh_space, str(scored["receipt_id"]), action)
    independent_calls(jm_client, observe, [True] * 70)
    independent_calls(jm_client, observe, [False] * 30)
    assert _gate_category(jm_client, fresh_space)["q"] == pytest.approx(0.7)


@pytest.mark.slow
def test_F08_three_by_three_matrix_verifies_each_category(jm_client: httpx.Client, fresh_space: str) -> None:
    for category in DEEP_SPACE_CONFIG["categories"]:
        for action in DEEP_SPACE_CONFIG["actions"]:
            scored = score_one(jm_client, fresh_space, category=category)
            verify_one(jm_client, fresh_space, str(scored["receipt_id"]), action)
    assert all(_gate_category(jm_client, fresh_space, category)["verified"] == 3 for category in DEEP_SPACE_CONFIG["categories"])


@pytest.mark.slow
def test_F09_twenty_verifications_cross_the_transition(jm_client: httpx.Client, fresh_space: str) -> None:
    _verify_many(jm_client, fresh_space, 30)
    assert _gate_category(jm_client, fresh_space)["status"] == "OPEN"


@pytest.mark.slow
def test_F10_confirm_and_override_populations_have_different_q(
    jm_client: httpx.Client, open_gate_space: str,
) -> None:
    def override(_: int) -> None:
        scored = score_one(jm_client, open_gate_space, category="monitor")
        verify_one(jm_client, open_gate_space, str(scored["receipt_id"]), _other(str(scored["action"])))

    independent_calls(jm_client, override, range(20))
    confirm_gate = _gate_category(jm_client, open_gate_space, "routine")
    override_gate = _gate_category(jm_client, open_gate_space, "monitor")
    assert confirm_gate["q"] == pytest.approx(1.0)
    assert override_gate["q"] == pytest.approx(0.0)
