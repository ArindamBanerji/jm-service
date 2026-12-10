"""Local rehearsal against hosted JM's genuine in-memory score, evidence and gate routes."""

from collections.abc import Iterator
from contextlib import contextmanager
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from jm_sdk.errors import JMAuthError, JMConnectionError, JMTimeoutError
from jm_hosted.config import Settings
from jm_hosted.main import create_app as create_hosted

from experiments.cdk.appointment_contract import LEGACY_FACTORS, SERVICES, repair_type_value
from experiments.cdk.live_adapter import ACTIONS, FACTORS, Adapter, Config, HostedDemo, create_app


@contextmanager
def rehearsal(
    monkeypatch: pytest.MonkeyPatch, *, legacy: bool = False
) -> Iterator[tuple[TestClient, HostedDemo, Adapter]]:
    key = Ed25519PrivateKey.generate()
    registry = {"tenant-a": {"cdk-attendance": {"demo": key.public_key().public_bytes_raw().hex()}}}
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps(registry))
    hosted = create_hosted(in_memory=True, settings=Settings(jm_env="development", database_url=""))
    monkeypatch.setattr("jm_hosted.main.app", hosted)
    with TestClient(hosted, headers={"X-API-Key": "demo-owner-a"}) as upstream:
        response = upstream.post(
            "/v1/spaces",
            json=dict(
                name="cdk-rehearsal",
                actions=list(ACTIONS),
                factors=list(LEGACY_FACTORS.values()) if legacy else list(FACTORS),
                categories=[
                    "honda_dallas__" + service
                    for service in (("oil_change", "diagnostic", "recall", "fleet") if legacy else SERVICES)
                ],
                oracle_policy="cdk-attendance",
                evidence_policy="attested_only",
            ),
        )
        response.raise_for_status()
        cfg = Config(UUID(response.json()["id"]), "tenant-a", "cdk-attendance", "demo", key)
        client = HostedDemo(api_key="synthetic-test-only", base_url="http://testserver", max_retries=0)
        client.close()
        monkeypatch.setattr(client._http, "client", upstream)
        adapter = Adapter(cfg, client)
        with TestClient(create_app(adapter)) as browser:
            yield browser, client, adapter


def appointment(service: str = "express_maintenance") -> dict:
    return dict(
        request_id=str(uuid4()),
        dealer="honda_dallas",
        service=service,
        factors=dict(zip(FACTORS, (0.7, 0.4, repair_type_value(service), 0.6, 0.3, 0.85))),
    )


def test_hosted_signed_rehearsal(monkeypatch: pytest.MonkeyPatch) -> None:
    with rehearsal(monkeypatch) as (browser, _, adapter):
        for index in range(21):
            payload = appointment()
            scored = browser.post("/cdk/live/score", json=payload)
            assert scored.status_code == 200, scored.text
            rid = scored.json()["receipt_id"]
            repeat = browser.post("/cdk/live/score", json=payload)
            assert repeat.json()["receipt_id"] == rid
            result = browser.post("/cdk/live/verify", json={"receipt_id": rid, "outcome": "show"})
            assert result.status_code == 200, result.text
            data = result.json()
            assert data["verdict"] == "CONFIRM" and data["last_step"] == "gate"
            assert data["learned"] is (index >= 19)
            assert data["gate"] == ("OPEN" if index >= 19 else "CLOSED")
            assert data["before"] is not None and data["after"] is not None
            assert (data["after"] != data["before"]) is data["learned"]
            verified = adapter.receipts[UUID(rid)].verified
            assert verified is not None and verified.evidence_source == "attested"
        missed = browser.post("/cdk/live/score", json=appointment()).json()["receipt_id"]
        missed_result = browser.post(
            "/cdk/live/verify", json={"receipt_id": missed, "outcome": "no_show"}
        ).json()
        assert missed_result["verdict"] == "NO_LABEL" and not missed_result["learned"]


@pytest.mark.parametrize(
    "exc",
    [
        JMConnectionError("private upstream"),
        JMTimeoutError("private upstream"),
        JMAuthError(401, {"detail": "private upstream"}),
    ],
)
def test_fallback_and_redaction(monkeypatch, exc):
    with rehearsal(monkeypatch) as (browser, client, _):

        def fail(*args, **kwargs):
            raise exc

        monkeypatch.setattr(client, "score", fail)
        response = browser.post("/cdk/live/score", json=appointment())
        assert response.status_code == 503
        assert response.json()["replay"] and response.json()["last_step"] == "ready"
        assert "private upstream" not in response.text


def test_verify_retries_resume_at_gate(monkeypatch):
    with rehearsal(monkeypatch) as (browser, client, _):
        rid = browser.post("/cdk/live/score", json=appointment()).json()["receipt_id"]
        body = dict(receipt_id=rid, outcome="show")
        seen = []
        original, original_gate = client.verify_demo, client.gate_demo

        def verify(*args):
            seen.append(args)
            return original(*args)

        def timeout(*args):
            raise JMTimeoutError("internal")

        monkeypatch.setattr(client, "verify_demo", verify)
        monkeypatch.setattr(client, "gate_demo", timeout)
        partial = browser.post("/cdk/live/verify", json=body).json()
        assert partial["last_step"] == "verified" and partial["verdict"] == "CONFIRM"
        monkeypatch.setattr(client, "gate_demo", original_gate)
        done = browser.post("/cdk/live/verify", json=body).json()
        assert done["last_step"] == "gate"
        assert browser.post("/cdk/live/verify", json=body).json() == done
        assert len(seen) == 1
        assert browser.post("/cdk/live/verify", json=dict(body, outcome="no_show")).status_code == 409


def test_concurrent_request_rejected(monkeypatch):
    with rehearsal(monkeypatch) as (browser, client, _), ThreadPoolExecutor(1) as pool:
        entered, release = Event(), Event()
        original = client.score

        def slow(*args, **kwargs):
            entered.set()
            assert release.wait(5)
            return original(*args, **kwargs)

        monkeypatch.setattr(client, "score", slow)
        pending = pool.submit(browser.post, "/cdk/live/score", json=appointment())
        try:
            assert entered.wait(5)
            busy = browser.post("/cdk/live/score", json=appointment())
            assert busy.status_code == 503 and busy.json()["replay"]
        finally:
            release.set()
        assert pending.result().status_code == 200
