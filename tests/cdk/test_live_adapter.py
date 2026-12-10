"""Synthetic CDK adapter contracts, exercised through the browser-facing routes."""

from uuid import uuid4

from jm_sdk.errors import JMRateLimitError, JMTimeoutError
from fastapi.testclient import TestClient

from experiments.cdk.live_adapter import Adapter, create_app
from experiments.cdk.live_adapter_test import (
    appointment,
    rehearsal,
    test_concurrent_request_rejected,
    test_fallback_and_redaction,
    test_hosted_signed_rehearsal,
    test_verify_retries_resume_at_gate,
)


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

        def cooldown(*args, **kwargs):
            raise JMRateLimitError(429, {}, retry_after_seconds=90)

        monkeypatch.setattr(client, "score", cooldown)
        response = browser.post("/cdk/live/score", json=appointment())
        assert response.status_code == 429 and response.headers["Retry-After"] == "90"


def test_scope_origin_and_invalid_fields(monkeypatch):
    with rehearsal(monkeypatch) as (browser, _, _):
        assert (
            browser.post(
                "/cdk/live/score", json=appointment(), headers={"Origin": "https://other.example"}
            ).status_code
            == 403
        )
        bad = dict(appointment(), space_id="private caller value")
        denied = browser.post("/cdk/live/score", json=bad)
        assert denied.status_code == 422 and "private caller value" not in denied.text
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
