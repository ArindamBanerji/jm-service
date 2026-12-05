from __future__ import annotations

from uuid import uuid4

import pytest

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
    import asyncio
    from datetime import datetime, timezone
    from sqlalchemy import insert, select
    from jm_hosted.db.models import api_keys, rate_windows
    tid, headers = tenant(db_client)
    async def fill() -> None:
        store = db_client.app.state.store
        async with store.sessions.begin() as session:
            key_id = (await session.execute(select(api_keys.c.id).where(api_keys.c.tenant_id == tid))).scalar_one()
            await session.execute(insert(rate_windows).values(key_id=key_id,
                minute=datetime.now(timezone.utc).replace(second=0, microsecond=0), used=60))
    asyncio.run(fill())
    response = db_client.get("/v1/spaces", headers=headers)
    assert response.status_code == 429 and response.headers["Retry-After"] == "60"
