from uuid import uuid4

from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import func, select
from tests.conftest import DeepClient
from tests.test_concurrency import pg_schema  # noqa: F401
from jm_hosted.config import Settings
from jm_hosted.selftest import score_probe, startup_check
from jm_hosted.db.models import tenants, decisions

from tests.p3_helpers import space, tenant


def test_durable_body_replay_and_validation(db_client, monkeypatch):
    _, headers = tenant(db_client)
    sid = space(db_client, headers)
    key = headers["Authorization"].removeprefix("Bearer ")
    path = f"/v1/spaces/{sid}/score"
    payload = {"reference": {"reference_id": "probe"}, "category": "routine", "factors": {"age": .5}}
    invalid = {**headers, "Idempotency-Key": "invalid"}
    denied = db_client.post(path, json=payload, headers=invalid)
    assert denied.status_code == 422
    assert denied.json() == {"detail": "Invalid request fields", "error": "invalid_request_fields", "stage": "validation"}
    state = db_client.app.state
    monkeypatch.setattr(state, "settings", state.settings.model_copy(
        update={"jm_rate_limit_exempt_keys": {key[:10]}}))
    detail = db_client.post(path, json=payload, headers=invalid)
    assert detail.status_code == 422
    assert detail.json()["field"] == "Idempotency-Key" and detail.json()["reason"] == "must be UUID"
    valid_headers = {**headers, "Idempotency-Key": str(uuid4())}
    bad_agent = db_client.post(path, json={**payload, "agent_id": "invalid"}, headers=valid_headers)
    assert bad_agent.status_code == 422 and bad_agent.json()["field"] == "agent_id"
    private_key = "private-customer-field"
    bad_factor = db_client.post(path, json={**payload, "factors": {private_key: 7}}, headers=valid_headers)
    assert bad_factor.status_code == 422 and bad_factor.json()["field"] == "factors"
    assert private_key not in bad_factor.text
    sensitive = {**payload, "reference": {"reference_id": "GB29NWBK60161331926819"}}
    preview = db_client.post(path, json=sensitive, headers={**headers, "Idempotency-Key": str(uuid4())})
    assert preview.status_code == 422
    assert preview.json()["field"] == "reference_id" and preview.json()["prefix"] == "GB29"
    assert sensitive["reference"]["reference_id"] not in preview.text
    receipts = set()
    for i in range(100):
        payload["reference"]["reference_id"] = f"probe-{i:04d}"
        response = db_client.post(path, json=payload, headers={**headers, "Idempotency-Key": str(uuid4())})
        assert response.status_code == 201, (i, response.text)
        receipts.add(response.json()["receipt_id"])
    assert len(receipts) == 100


def test_deep_health_isolated_from_tenant(db_client):
    _, headers = tenant(db_client)
    sid = space(db_client, headers)
    async def row_counts():
        async with db_client.app.state.store.sessions() as session:
            return [await session.scalar(select(func.count()).select_from(table)) for table in (tenants, decisions)]

    before = db_client.portal.call(row_counts)
    response = db_client.get("/health/deep", headers=headers)
    assert response.status_code == 200, response.text
    assert db_client.portal.call(row_counts) == before
    assert set(response.json()["timings"]) == {"create_ms", "score_ms", "delete_ms"}
    assert all(t >= 0 for t in response.json()["timings"].values())
    assert [s["id"] for s in db_client.get("/v1/spaces", headers=headers).json()["items"]] == [sid]
    assert db_client.get("/v1/usage", headers=headers).json()["scored"] == 0


@pytest.mark.asyncio
async def test_postgres_scoring_probe_rolls_back(pg_schema, api_environment):
    store = pg_schema.store()
    try:
        results = await score_probe(store, Settings(database_url=pg_schema.url, jm_db_schema="jm"))
        assert set(results) == {"create_ms", "score_ms", "delete_ms"}
        async with store.sessions() as session:
            assert await session.scalar(select(func.count()).select_from(tenants)) == 0
            assert await session.scalar(select(func.count()).select_from(decisions)) == 0
    finally:
        await store.close()


def test_scorer_failure_rolls_back_diagnostic_tenant(db_client, monkeypatch):
    _, headers = tenant(db_client)
    async def count_tenants():
        async with db_client.app.state.store.sessions() as session:
            return await session.scalar(select(func.count()).select_from(tenants))

    before = db_client.portal.call(count_tenants)
    def broken(*args, **kwargs):
        raise ValueError("diagnostic failure")
    monkeypatch.setattr("jm_hosted.routers.spaces.build_scorer", broken)
    response = db_client.get("/health/deep", headers=headers)
    assert response.status_code == 503 and response.json()["stage"] == "scorer"
    assert response.json()["operation"] == "create" and response.json()["upstream_status"] == 422
    assert db_client.portal.call(count_tenants) == before


def test_startup_failure_exits_without_rendering_database_details(monkeypatch, caplog):
    monkeypatch.setattr("jm_hosted.selftest.startup_probe",
                        AsyncMock(side_effect=RuntimeError("private diagnostic parameters")))
    assert startup_check() == 1
    assert "RuntimeError" in caplog.text
    assert "private diagnostic parameters" not in caplog.text


def test_counterfactual_limit_survives_app_restart(db_client, monkeypatch):
    _, headers = tenant(db_client)
    sid = space(db_client, headers)
    url = f"/v1/spaces/{sid}/counterfactual"
    monkeypatch.setattr("jm_hosted.routers.counterfactual._MAX_PER_MINUTE", 1)
    first = db_client.post(url, json={}, headers=headers)
    assert first.status_code == 200, first.text
    from fastapi.testclient import TestClient
    from jm_hosted.main import create_app

    with TestClient(create_app()) as second:
        denied = second.post(url, json={}, headers=headers)
        assert denied.status_code == 429 and denied.json()["exempt"] is False
        assert 1 <= int(denied.headers["Retry-After"]) <= 60


def test_registration_requires_valid_exempt_key(db_client, monkeypatch):
    _, headers = tenant(db_client)
    state = db_client.app.state
    key = headers["Authorization"].split()[1]
    monkeypatch.setattr(state, "settings", state.settings.model_copy(
        update={"jm_rate_limit_exempt_keys": {key[:10]}}))
    monkeypatch.setattr(state.store, "registration_retry_after", AsyncMock(return_value=25))
    payload = {"email": "registration-probe@example.invalid"}
    denied = db_client.post("/register", json=payload)
    assert denied.status_code == 429
    assert denied.headers["Retry-After"] == "25"
    assert denied.json()["exempt"] is False and denied.json()["error"] == "registration_limit"
    assert db_client.post("/register", json=payload, headers=headers).status_code == 201


@pytest.mark.parametrize("status,delay", [(429, 3600), (400, 0), (403, 0), (422, 0)])
def test_deep_client_returns_without_retry(status, delay, monkeypatch):
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(status, headers={"Retry-After": str(delay)})
    def unexpected_sleep(seconds):
        pytest.fail(f"Unexpected retry delay of {seconds}")
    monkeypatch.setattr("tests.conftest.time.sleep", unexpected_sleep)
    with DeepClient(transport=httpx.MockTransport(respond)) as client:
        assert client.get("https://test.invalid").status_code == status
    assert len(calls) == 1
