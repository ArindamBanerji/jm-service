"""Legacy browser adapter tests plus fixed-operations replay contracts."""

from __future__ import annotations

from typing import Any, cast
from uuid import uuid4, UUID

from fastapi.testclient import TestClient
from jm_sdk.errors import JMRateLimitError, JMTimeoutError

from experiments.cdk.live_adapter import Adapter, create_app
from experiments.cdk.live_adapter_test import appointment, rehearsal
from experiments.cdk.fixed_ops.live_adapter import FixedOpsAdapter, ScoreInput, VerifyInput, create_app as fixed_app


def test_retry_after_and_score_idempotency(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime
    import httpx
    from experiments.cdk.live_adapter import HostedDemo
    deadline = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=90), usegmt=True)
    upstream = httpx.Response(429, headers={"Retry-After": deadline})
    HostedDemo.normalize_retry_after(upstream)
    assert 89 <= int(upstream.headers["Retry-After"]) <= 90
    with rehearsal(monkeypatch) as (browser, client, _):
        keys = []
        original = client.score
        def limited(*args, **kwargs):
            keys.append(kwargs["idempotency_key"])
            if len(keys) == 1:
                raise JMRateLimitError(429, {}, retry_after_seconds=0)
            return original(*args, **kwargs)
        monkeypatch.setattr(client, "score", limited)
        payload = appointment()
        assert browser.post("/cdk/live/score", json=payload).status_code == 200
        assert [str(k) for k in keys] == [payload["request_id"]] * 2
        def cooldown(*args, **kwargs): raise JMRateLimitError(429, {}, retry_after_seconds=90)
        monkeypatch.setattr(client, "score", cooldown)
        response = browser.post("/cdk/live/score", json=appointment())
        assert response.status_code == 429 and response.headers["Retry-After"] == "90"


def test_scope_origin_and_invalid_fields(monkeypatch):
    with rehearsal(monkeypatch) as (browser, _, _):
        assert browser.post("/cdk/live/score", json=appointment(), headers={"Origin": "https://other.example"}).status_code == 403
        bad = dict(appointment(), space_id="private caller value")
        denied = browser.post("/cdk/live/score", json=bad)
        assert denied.status_code == 422 and "private caller value" not in denied.text
        mismatch = appointment("brake_service")
        mismatch["factors"]["repair_order_type"] = 1.0
        assert browser.post("/cdk/live/score", json=mismatch).status_code == 422
        unknown = browser.post("/cdk/live/verify", json=dict(receipt_id=str(uuid4()), outcome="show"))
        assert unknown.status_code == 404
    with TestClient(create_app(Adapter(None, None))) as browser:
        assert browser.post("/cdk/live/score", json=appointment()).json()["replay"]


def test_uncertain_verify_keeps_signed_observation_identical(monkeypatch):
    with rehearsal(monkeypatch) as (browser, client, _):
        rid = browser.post("/cdk/live/score", json=appointment()).json()["receipt_id"]
        verify = client.verify_demo
        committed = []
        def lose_first_reply(*args):
            result = verify(*args)
            committed.append(result)
            if len(committed) == 1:
                raise JMTimeoutError("reply lost")
            return result
        monkeypatch.setattr(client, "verify_demo", lose_first_reply)
        payload = dict(receipt_id=rid, outcome="show")
        assert browser.post("/cdk/live/verify", json=payload).json()["last_step"] == "scored"
        assert browser.post("/cdk/live/verify", json=payload).json()["last_step"] == "gate"
        assert len(committed) == 2 and committed[0] == committed[1]


def test_all_services_score_and_verify_in_existing_space(monkeypatch):
    from experiments.cdk.appointment_contract import FACTORS, LEGACY_FACTORS, SERVICES
    for legacy in (True, False):
        with rehearsal(monkeypatch, legacy=legacy) as (browser, client, adapter):
            # This contract test exercises all service buckets within one minute.
            cast(Any, client._http.client).app.state.fixture_plans = {"tenant-a": "pro"}
            for service in SERVICES:
                draft = appointment(service)
                response = browser.post("/cdk/live/score", json=draft)
                assert response.status_code == 200, response.text
                score = response.json()
                record = adapter.receipts[UUID(score["receipt_id"])]
                assert list(record.wire_factors) == (list(LEGACY_FACTORS.values()) if legacy else list(FACTORS))
                assert list(record.wire_factors.values()) == list(draft["factors"].values())
                bucket = ({"express_maintenance": "oil_change", "recall_campaign": "recall"}.get(service, "diagnostic") if legacy else service)
                assert score["category"] == "honda_dallas__" + bucket
                result = browser.post("/cdk/live/verify", json=dict(receipt_id=score["receipt_id"], outcome="show"))
                assert result.status_code == 200 and result.json()["verdict"] == "CONFIRM"
                assert result.json()["before"] is not None and result.json()["after"] is not None


def test_adapter_accepts_entity_memory_fields(monkeypatch) -> None:
    from experiments.cdk.live_adapter import HostedDemo

    payload = {
        "receipt_id": str(uuid4()),
        "action": "offer_better_slot",
        "ranked": [{"action": "offer_better_slot", "probability": 0.8, "distance": 0.2}],
        "confidence": 0.8,
        "category": "maintenance",
        "tier": "PROPOSE",
        "revision": 4,
        "uncertainty_score": 0.15,
        "propagated_factors": {"prior_show_rate": 0.7},
        "entity_offset": -0.04,
        "entity_count": 3,
        "entity_stats": {"count": 3, "mean": 0.67},
    }
    client = HostedDemo()
    monkeypatch.setattr(client._http, "request", lambda *_args, **_kwargs: payload)

    score = client.score(
        uuid4(), "maintenance", {"prior_show_rate": 0.7}, {"reference_id": "ref-1"},
        idempotency_key=uuid4(),
    )

    assert score.entity_offset == -0.04
    assert score.entity_count == 3
    assert score.entity_stats == {"count": 3, "mean": 0.67}
    assert score.uncertainty_score == 0.15
    assert score.propagated_factors == {"prior_show_rate": 0.7}
    client.close()


def test_adapter_parses_legacy_response_without_entity_fields(monkeypatch) -> None:
    from experiments.cdk.live_adapter import HostedDemo

    payload = {
        "receipt_id": str(uuid4()),
        "action": "offer_better_slot",
        "ranked": [{"action": "offer_better_slot", "probability": 0.8, "distance": 0.2}],
        "confidence": 0.8,
        "category": "maintenance",
        "tier": "PROPOSE",
        "revision": 4,
    }
    client = HostedDemo()
    monkeypatch.setattr(client._http, "request", lambda *_args, **_kwargs: payload)

    score = client.score(
        uuid4(), "maintenance", {"prior_show_rate": 0.7}, {"reference_id": "ref-legacy"},
        idempotency_key=uuid4(),
    )

    assert score.entity_offset == 0.0
    assert score.entity_count == 0
    assert score.entity_stats is None
    assert score.uncertainty_score is None
    assert score.propagated_factors == {}
    client.close()


FACTORS6 = (0.8, 0.7, 0.4, 0.6, 0.3, 0.9)


class NoNetwork:
    def score(self, **kwargs: object) -> dict[str, object]: raise AssertionError("replay must not call JM")
    def verify(self, **kwargs: object) -> dict[str, object]: raise AssertionError("replay must not call JM")


class FakeClient:
    def score(self, **kwargs: object) -> dict[str, object]: return {"recommended": "offer_better_slot", "confidence": 0.8}
    def verify(self, **kwargs: object) -> dict[str, object]: return {"verdict": "CONFIRM", "learned": True}


def fixed_request(key: str = "score-1") -> ScoreInput:
    return ScoreInput(scenario="CDK-06", store="honda/dallas", kind="attendance", category="maintenance", case_id="case-1", idempotency_key=key, factors=FACTORS6)


def test_fixed_ops_replay_score_and_verify_do_not_call_network() -> None:
    adapter = FixedOpsAdapter(client=NoNetwork())
    scored = adapter.score(fixed_request())
    verified = adapter.verify(VerifyInput(receipt_id=str(scored["receipt_id"]), executed_action="offer_better_slot", outcome_ref="ro-1", idempotency_key="verify-1"))
    assert scored["mode"] == "replay" and verified["verdict"] == "CONFIRM" and verified["learned"] is True


def test_fixed_ops_live_client_is_used_only_when_enabled() -> None:
    result = FixedOpsAdapter(replay=False, client=FakeClient()).score(fixed_request("live-1"))
    assert result["mode"] == "live" and result["replay"] is False


def test_fixed_ops_warmup_uses_frozen_baseline() -> None:
    assert FixedOpsAdapter().warmup()["accuracy"] == 0.81


def test_fixed_ops_named_space_is_reused_and_axes_are_canonical() -> None:
    adapter = FixedOpsAdapter()
    first = adapter.get_or_create_space("demo")
    assert adapter.get_or_create_space("demo") is first
    assert len(first["categories"]) == 6 and len(first["attendance_actions"]) == 5 and len(first["acceptance_actions"]) == 4


def test_fixed_ops_fastapi_replay_endpoints() -> None:
    with TestClient(fixed_app(FixedOpsAdapter())) as client:
        response = client.post("/cdk/live/fixed-ops/score", json=fixed_request().model_dump())
        assert response.status_code == 200
        body = response.json()
        verified = client.post("/cdk/live/fixed-ops/verify", json={"receipt_id": body["receipt_id"], "executed_action": body["recommended"], "outcome_ref": "ro-1", "idempotency_key": "verify-api"})
        assert verified.status_code == 200 and verified.json()["learned"] is True


def test_fixed_ops_idempotent_score_and_verify() -> None:
    adapter = FixedOpsAdapter()
    a = adapter.score(fixed_request("same"))
    assert a == adapter.score(fixed_request("same"))
    payload = VerifyInput(receipt_id=str(a["receipt_id"]), executed_action=str(a["recommended"]), outcome_ref="ro", idempotency_key="same-v")
    assert adapter.verify(payload) == adapter.verify(payload)


def test_fixed_ops_acceptance_space_and_evidence_provenance() -> None:
    result = FixedOpsAdapter().score(ScoreInput(scenario="CDK-11", store="acceptance/service", kind="acceptance", category="maintenance", case_id="flag-1", idempotency_key="a-1", factors=FACTORS6))
    assert result["recommended"] == "stage_parts_now" and "D01-D04" in result["source"]
