from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from jm_hosted.storage.postgres import PostgresStore


@pytest.mark.parametrize("zdr", [False, True])
def test_tenant_policy_immutable(migrated_url: str, zdr: bool) -> None:
    async def run() -> None:
        store = PostgresStore(migrated_url)
        tenant_id = await store.create_tenant(f"{uuid4()}@example.test", zdr)
        row = await store.tenant(tenant_id)
        assert row is not None and row["zdr"] is zdr
        await store.close()
    asyncio.run(run())


def test_key_create_lookup_revoke(migrated_url: str) -> None:
    async def run() -> None:
        store = PostgresStore(migrated_url)
        tenant_id = await store.create_tenant("owner@example.test", False)
        key_id = await store.create_key(tenant_id, "digest-1", "owner")
        key = await store.key_by_hash("digest-1")
        assert key is not None and key["tenant_id"] == tenant_id
        assert await store.revoke_key(tenant_id, key_id)
        assert await store.key_by_hash("digest-1") is None
        assert not await store.revoke_key(tenant_id, key_id)
        await store.close()
    asyncio.run(run())


def test_key_tenant_isolation(migrated_url: str) -> None:
    async def run() -> None:
        store = PostgresStore(migrated_url)
        a = await store.create_tenant("a@example.test", False)
        b = await store.create_tenant("b@example.test", False)
        key_id = await store.create_key(a, "digest-a", "owner")
        assert not await store.revoke_key(b, key_id)
        assert await store.key_by_hash("digest-a") is not None
        await store.close()
    asyncio.run(run())


def test_rate_limit(migrated_url: str) -> None:
    from datetime import datetime, timezone
    async def run() -> None:
        store = PostgresStore(migrated_url)
        tenant_id = await store.create_tenant("rate@example.test", False)
        key_id = await store.create_key(tenant_id, "digest-rate", "owner")
        now = datetime.now(timezone.utc)
        assert await store.rate_limit(key_id, 2, now)
        assert await store.rate_limit(key_id, 2, now)
        assert not await store.rate_limit(key_id, 2, now)
        await store.close()
    asyncio.run(run())


def test_space_scoped_lookup(db_client) -> None:
    from tests.p3_helpers import tenant, space
    a, ha = tenant(db_client)
    b, hb = tenant(db_client)
    space_id = space(db_client, ha)
    assert db_client.get("/v1/spaces", headers=ha).json()["items"][0]["id"] == space_id
    assert db_client.get("/v1/spaces", headers=hb).json()["items"] == []
    assert db_client.get(f"/v1/spaces/{space_id}/gate", headers=hb).status_code == 404


def test_decision_scoped_lookup(db_client) -> None:
    from tests.p3_helpers import tenant, space, score
    a, ha = tenant(db_client)
    b, hb = tenant(db_client)
    space_id = space(db_client, ha)
    receipt = score(db_client, ha, space_id)["receipt_id"]
    store = db_client.app.state.store
    own, foreign = asyncio.run(_concurrent_decisions(store, a, b, receipt))
    assert own is not None and foreign is None


async def _concurrent_decisions(store, a: str, b: str, receipt: str):
    return await asyncio.gather(store.decision(a, receipt), store.decision(b, receipt))


def test_score_replay_does_not_charge_twice(db_client) -> None:
    from tests.p3_helpers import tenant, space
    a, h = tenant(db_client)
    space_id = space(db_client, h)
    request_headers = {**h, "Idempotency-Key": str(uuid4())}
    payload = {"reference": {"reference_id": "case_1"}, "category": "routine", "factors": {"age": 0.5}}
    first = db_client.post(f"/v1/spaces/{space_id}/score", headers=request_headers, json=payload)
    second = db_client.post(f"/v1/spaces/{space_id}/score", headers=request_headers, json=payload)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["receipt_id"] == second.json()["receipt_id"]
    from datetime import datetime, timezone
    usage = asyncio.run(db_client.app.state.store.usage(a, datetime.now(timezone.utc).date().replace(day=1)))
    assert usage["scored"] == 1


def test_space_replay_and_conflict(db_client) -> None:
    from tests.p3_helpers import tenant
    _, headers = tenant(db_client)
    config = {"name": "fixed", "categories": ["routine"], "actions": ["do", "wait"],
              "factors": ["age"], "oracle_policy": "fixture"}
    first = db_client.post("/v1/spaces", headers=headers, json=config)
    second = db_client.post("/v1/spaces", headers=headers, json=config)
    conflicting = db_client.post("/v1/spaces", headers=headers, json={**config, "factors": ["age2"]})
    assert (first.status_code, second.status_code, conflicting.status_code) == (201, 200, 409)
    assert first.json()["id"] == second.json()["id"]
