import json
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.seed_expertise_journey import Conflict, FIXTURE, JourneyClient, seed_journey
from tests.test_signed_evidence import _body


@pytest.fixture
def demo(client, headers, tmp_path, monkeypatch):
    fixture = json.loads(FIXTURE.read_bytes())
    key = Ed25519PrivateKey.generate()
    registry = {"tenant-a": {fixture["oracle_policy"]: {"v1": key.public_key().public_bytes_raw().hex()}}}
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps(registry))
    client.app.state.fixture_plans = {"tenant-a": "pro"}
    client.headers.update({"X-API-Key": headers["X-API-Key"]})
    return JourneyClient(client, "tenant-a", key), fixture, tmp_path / "private" / "journal.json"


def test_resume_after_score_before_verify(demo, monkeypatch):
    client, fixture, journal = demo
    request = client.data
    seen = []

    def interrupt(method, path, **kwargs):
        if path.endswith("/verify"):
            seen.append(kwargs["json"])
            if len(seen) == 1:
                raise ConnectionError("interrupted after score")
        return request(method, path, **kwargs)

    monkeypatch.setattr(client, "data", interrupt)
    with pytest.raises(ConnectionError):
        seed_journey(*demo)
    state = json.loads(journal.read_bytes())
    mature = state["spaces"][fixture["spaces"]["mature"]["name"]]
    assert mature["next"] == 0 and mature["pending"]["body"] == seen[0]
    # Cross-check the signed-quality body against the hosted signing fixture.
    p = mature["pending"]
    b = p["body"]
    claims = {k: v for k, v in b.items() if k != "signed_evidence"}
    claims.update({k: v for k, v in b["signed_evidence"].items() if k != "signature"})
    claims.update(protocol="jm-evidence-v1", tenant_id=client.tenant, space_id=mature["id"],
                  reference_id=p["score"]["reference"]["reference_id"], outcome_schema="quality_v1",
                  oracle_policy=fixture["oracle_policy"])
    assert b == dict(_body(client.signer, claims), outcome_quality=p["quality"])
    result = seed_journey(*demo)
    assert seen[1] == seen[0]
    assert result.spaces["mature"]["jev"]["paired"] == 150


def test_identical_rerun_has_no_extra_decisions(demo, monkeypatch):
    first = seed_journey(*demo)
    client = demo[0]
    request = client.request

    def readonly(method, path, **kwargs):
        assert method == "GET", path
        return request(method, path, **kwargs)

    monkeypatch.setattr(client, "request", readonly)
    assert seed_journey(*demo) == first


def test_unowned_space_and_conflict_abort(demo, monkeypatch):
    client, fixture, journal = demo
    client.data("POST", "/v1/spaces", json=dict(name=fixture["spaces"]["mature"]["name"],
                categories=["other"], actions=["a", "b"], factors=["x"], oracle_policy="other"))
    with pytest.raises(Conflict, match="Unowned"):
        seed_journey(*demo)
    assert not journal.exists()
    assert client.data("GET", "/v1/usage")["scored"] == 0
    monkeypatch.setattr(client.http, "request", lambda *a, **k: httpx.Response(409))
    with pytest.raises(Conflict, match="Conflicting state"):
        client.request("POST", "/v1/spaces")


def test_seed_respects_retry_after():
    replies = iter([httpx.Response(429, json={"error": "rate_limited"}, headers={"Retry-After": "3"}),
                    httpx.Response(201, json={"ok": True})])
    calls = []
    waits = []

    def send(request):
        calls.append((request.headers["Idempotency-Key"], request.content))
        return next(replies)

    with httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(send)) as http:
        api = JourneyClient(http, "fixture", sleep=waits.append)
        assert api.data("POST", "/score", json={"x": 1}, headers={"Idempotency-Key": "stable"})["ok"]
    assert calls[0] == calls[1] and waits == [3]


def test_mature_and_early_actual_counts(demo, tmp_path: Path):
    result = seed_journey(*demo)
    result.export(tmp_path / "summary.json")
    saved = json.loads((tmp_path / "summary.json").read_bytes())
    for phase, expected in (("mature", (200, 150, 4)), ("early", (30, 10, 0))):
        data = saved["spaces"][phase]
        assert len(data["gates"]) == 9
        assert (data["jev"]["scored"], data["jev"]["paired"],
                sum(g["status"] == "OPEN" for g in data["gates"])) == expected
        assert sum(g["attested_count"] for g in data["gates"]) == expected[1]
    mature = saved["spaces"]["mature"]
    assert list(mature["subject_counts"].values()) == [50] * 3
    assert mature["receipt"]["entity_count"] > 0 and "receipt_id" not in mature["receipt"]
    assert len({row["accuracy"] for row in mature["accuracy_history"]}) > 1
