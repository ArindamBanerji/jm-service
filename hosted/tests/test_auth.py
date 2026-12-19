from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert

from jm_hosted.db.models import rate_windows
from jm_hosted.middleware.auth import hash_key
from tests.p3_helpers import tenant, space


def test_key_hash_deterministic() -> None:
    assert hash_key("token", "pepper") == hash_key("token", "pepper")


@pytest.mark.parametrize("token,pepper", [("token", ""), ("", "pepper")])
def test_key_hash_rejects_missing_secret(token: str, pepper: str) -> None:
    with pytest.raises(ValueError):
        hash_key(token, pepper)


def test_database_mode_requires_bearer(db_client) -> None:
    tenant(db_client)
    assert db_client.get("/v1/spaces").status_code == 401
    assert db_client.get("/v1/spaces", headers={"X-API-Key": "demo-owner-a"}).status_code == 401


def test_valid_bearer(db_client) -> None:
    _, headers = tenant(db_client)
    response = db_client.get("/v1/spaces", headers=headers)
    assert response.status_code == 200 and response.json()["items"] == []


def test_revoked_bearer(db_client) -> None:
    tid, owner = tenant(db_client)
    response = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"})
    key = response.json()
    assert db_client.delete(f"/v1/tenants/{tid}/keys/{key['key_id']}", headers=owner).status_code == 204
    assert db_client.get("/v1/spaces", headers={"Authorization": "Bearer " + key["api_key"]}).status_code == 401


def test_scorer_cannot_create_space(db_client) -> None:
    tid, owner = tenant(db_client)
    response = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"})
    scorer = {"Authorization": "Bearer " + response.json()["api_key"]}
    payload = {"name": "other", "categories": ["c"], "actions": ["a", "b"],
               "factors": ["f"], "oracle_policy": "fixture"}
    assert db_client.post("/v1/spaces", headers=scorer, json=payload).status_code == 403


def test_verifier_cannot_score(db_client) -> None:
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    response = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "verifier"})
    verifier = {"Authorization": "Bearer " + response.json()["api_key"], "Idempotency-Key": str(uuid4())}
    payload = {"reference": {"reference_id": "case"}, "category": "routine", "factors": {"age": .5}}
    assert db_client.post(f"/v1/spaces/{sid}/score", headers=verifier, json=payload).status_code == 403


def test_http_rate_limit(db_client) -> None:
    tid, headers = tenant(db_client)
    _fill_rate_window(db_client, tid)
    response = db_client.get("/v1/spaces", headers=headers)
    assert response.status_code == 429 and response.headers["Retry-After"] == "60"


def _fill_rate_window(client: TestClient, tenant_id: str) -> None:
    async def fill() -> None:
        store = cast(Any, client.app).state.store
        async with store.sessions.begin() as session:
            await session.execute(insert(rate_windows).values(
                tenant_id=tenant_id, minute=datetime.now(timezone.utc).replace(second=0, microsecond=0), used=60))
    asyncio.run(fill())


def test_exempt_key_no_rate_limit(db_client) -> None:
    tenant_id, headers = tenant(db_client)
    key = headers["Authorization"][7:]
    db_client.app.state.settings = db_client.app.state.settings.model_copy(
        update={"jm_rate_limit_exempt_keys": {key[:10]}})
    _fill_rate_window(db_client, tenant_id)
    responses = [db_client.get("/v1/spaces", headers=headers) for _ in range(50)]
    assert all(response.status_code == 200 for response in responses)


def test_non_exempt_key_still_limited(db_client) -> None:
    tenant_id, headers = tenant(db_client)
    _fill_rate_window(db_client, tenant_id)
    responses = [db_client.get("/v1/spaces", headers=headers) for _ in range(50)]
    assert all(response.status_code == 429 for response in responses)


def test_exempt_still_authenticates(db_client) -> None:
    _, headers = tenant(db_client)
    key = headers["Authorization"][7:]
    wrong_key = key[:-1] + ("A" if key[-1] != "A" else "B")
    db_client.app.state.settings = db_client.app.state.settings.model_copy(
        update={"jm_rate_limit_exempt_keys": {key[:10]}})
    response = db_client.get("/v1/spaces", headers={"Authorization": "Bearer " + wrong_key})
    assert response.status_code == 401
