from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from jm_hosted.db.models import monthly_usage, rate_windows
from tests.conftest import DeepClient, _deep_idempotency, score_one
from tests.p3_helpers import space, tenant


@pytest.mark.parametrize("combined", [False, True], ids=["hosted", "combined"])
def test_key_scoped_score_limits(db_client, monkeypatch, combined):
    now = datetime.now(timezone.utc)
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    monkeypatch.setattr("jm_hosted.middleware.auth.datetime", clock)
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    issued = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"})
    assert issued.status_code == 201, issued.text
    ordinary = {"Authorization": "Bearer " + issued.json()["api_key"]}
    state = db_client.app.state
    monkeypatch.setattr(state, "settings", state.settings.model_copy(update={
        "jm_rate_limit_exempt_keys": {owner["Authorization"].removeprefix("Bearer ")},
    }))

    async def fill_month():
        async with state.store.sessions.begin() as session:
            await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid)
                                  .values(scored=10_000))

    db_client.portal.call(fill_month)
    if combined:
        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
        monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
        import combined_app
        monkeypatch.setattr(combined_app.app, "state", state)
        client = TestClient(combined_app.app, base_url="http://testserver/jm/")
    else:
        client = db_client
    try:
        denied = client.get("v1/spaces")
        assert denied.status_code == 401
        assert denied.json()["stage"] == "auth" and denied.json()["error"] == "invalid_api_key"
        raw_key = owner["Authorization"].removeprefix("Bearer ")
        for headers in ({"X-API-Key": raw_key}, {"Authorization": raw_key}):
            assert client.get("v1/usage", headers=headers).status_code == 200
        path = f"v1/spaces/{sid}/score"
        payload = {"reference": {"reference_id": "cap-test"}, "category": "routine", "factors": {"age": .5}}
        blocked = client.post(path, json=payload, headers={**ordinary, **_deep_idempotency()})
        assert blocked.status_code == 429 and blocked.json()["error"] == "decision_limit_reached"

        # Fill this window after exercising the monthly denial.
        async def fill_minute():
            async with state.store.sessions.begin() as session:
                await session.execute(update(rate_windows).where(rate_windows.c.tenant_id == tid,
                    rate_windows.c.minute == now.replace(second=0, microsecond=0))
                    .values(used=60))

        db_client.portal.call(fill_minute)
        limited = client.post(path, json=payload, headers={**ordinary, **_deep_idempotency()})
        assert limited.status_code == 429 and limited.json()["detail"] == "Rate limit exceeded"
        assert limited.json()["stage"] == "auth" and limited.json()["error"] == "rate_limited"
        headers = {**owner, **_deep_idempotency()}
        accepted = client.post(path, json=payload, headers=headers)
        assert accepted.status_code == 201, accepted.text
        replay = client.post(path, json=payload, headers=headers)
        assert replay.status_code == 200 and replay.json()["receipt_id"] == accepted.json()["receipt_id"]
        assert client.get("v1/usage", headers=owner).json()["scored"] == 10_001
    finally:
        if combined:
            client.close()


@pytest.mark.parametrize("statuses,monthly,waits", [
    ([429, 201], False, [5]), ([429] * 4, False, [5] * 3), ([429], True, []),
])
def test_tb1_retry_reuses_request(monkeypatch, statuses, monthly, waits):
    sleeps = []
    monkeypatch.setattr("tests.conftest.time.sleep", sleeps.append)
    calls = []
    def handle(request):
        calls.append((request.content, request.headers["Idempotency-Key"]))
        return httpx.Response(statuses[len(calls) - 1], json={
            "error": "decision_limit_reached" if monthly else "throttled"})

    with DeepClient(transport=httpx.MockTransport(handle)) as client:
        result = client.post("https://test.invalid/score", headers=_deep_idempotency(), json={"case": 1})
    assert result.status_code == statuses[-1]
    assert sleeps == waits and len(calls) == len(statuses) and len(set(calls)) == 1
    assert UUID(calls[0][1]).version == 4


@pytest.mark.parametrize(("fast", "local", "attempts"), [(True, False, 2), (False, False, 4), (True, True, 1)])
def test_verify_retry_budget(fast, local, attempts, monkeypatch):
    sleeps = []
    calls = []
    monkeypatch.setattr("tests.conftest.time.sleep", sleeps.append)

    def respond(request):
        calls.append(request.content)
        return httpx.Response(429, headers={"Retry-After": "1"})

    with DeepClient(fast=fast, local=local, transport=httpx.MockTransport(respond)) as api:
        result = api.post("https://test.invalid/v1/spaces/space/verify", json={"case": 1})
    assert result.status_code == 429 and len(calls) == attempts
    assert sleeps == [1] * (attempts - 1) and len(set(calls)) == 1


def test_score_replays_after_connection_reset():
    calls = []

    def respond(request):
        calls.append((request.content, request.headers["Idempotency-Key"]))
        if len(calls) == 1:
            raise httpx.ReadError("socket closed", request=request)
        return httpx.Response(200, json={"receipt_id": "original"})

    with DeepClient(base_url="https://test.invalid", transport=httpx.MockTransport(respond)) as api:
        assert score_one(api, "space")["receipt_id"] == "original"
    assert len(calls) == 2 and calls[0] == calls[1]


@pytest.mark.parametrize("path,key,attempts", [("score", True, 2), ("score", False, 1), ("feedback", True, 1)])
def test_reset_replay_is_bounded_and_requires_idempotent_score(path, key, attempts):
    calls = []

    def respond(request):
        calls.append(request)
        raise httpx.ReadError("socket closed", request=request)

    with DeepClient(base_url="https://test.invalid", transport=httpx.MockTransport(respond)) as api:
        with pytest.raises(httpx.ReadError):
            api.post(f"/{path}", json={"case": 1}, headers=_deep_idempotency() if key else {})
    assert len(calls) == attempts
