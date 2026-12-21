"""Tenant IP restrictions are enforced after key resolution."""
from __future__ import annotations

import asyncio
import pytest

from sqlalchemy import select

from jm_hosted.db.models import billing_accounts
from tests.p3_helpers import tenant


@pytest.fixture
def ip_client(db_client):
    db_client._transport.client = ("127.0.0.1", 50000)
    return db_client


def _set(client, tid: str, headers: dict[str, str], cidrs: list[str]):
    return client.post(f"/v1/tenants/{tid}/ip-allowlist", headers=headers, json={"cidrs": cidrs})


def test_ip_allowlist_null_allows_all(ip_client) -> None:
    db_client = ip_client
    _, owner = tenant(db_client)
    assert db_client.get("/v1/spaces", headers=owner).status_code == 200


def test_ip_allowlist_allows_matching(ip_client) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    assert _set(db_client, tid, owner, ["127.0.0.1/32"]).status_code == 200
    assert db_client.get("/v1/spaces", headers=owner).status_code == 200


def test_ip_allowlist_blocks_non_matching(ip_client, caplog) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    assert _set(db_client, tid, owner, ["203.0.113.0/24"]).status_code == 200
    response = db_client.get("/v1/spaces", headers=owner)
    assert response.status_code == 403
    assert response.json() == {"detail": "Request IP not in tenant allowlist", "error": "ip_not_allowed", "stage": "auth"}
    event, = [r for r in caplog.records if getattr(r, "event", "") == "client_ip_denied"]
    assert (event.tenant_id, event.client_ip, event.allowed_cidrs) == (tid, "127.0.0.1", ["203.0.113.0/24"])
    assert owner["Authorization"] not in event.getMessage()


def test_ip_allowlist_empty_allows_all(ip_client) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    assert _set(db_client, tid, owner, ["127.0.0.1/32"]).status_code == 200
    response = _set(db_client, tid, owner, [])
    assert response.status_code == 200 and response.json()["count"] == 0
    assert db_client.get("/v1/spaces", headers=owner).status_code == 200


def test_ip_allowlist_cidr_range(ip_client) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    assert _set(db_client, tid, owner, ["127.0.0.7/24"]).json()["allowed_cidrs"] == ["127.0.0.0/24"]
    assert db_client.get("/v1/spaces", headers=owner).status_code == 200


def test_ip_allowlist_max_entries(ip_client) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    cidrs = [f"192.0.2.{i}/32" for i in range(21)]
    assert _set(db_client, tid, owner, cidrs).status_code == 422


def test_ip_allowlist_invalid_cidr(ip_client) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    assert _set(db_client, tid, owner, ["not-a-cidr"]).status_code == 422


def test_ip_allowlist_owner_only(ip_client) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    issued = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"})
    scorer = {"Authorization": "Bearer " + issued.json()["api_key"]}
    assert _set(db_client, tid, scorer, ["127.0.0.1/32"]).status_code == 403
    assert db_client.get(f"/v1/tenants/{tid}/ip-allowlist", headers=scorer).status_code == 403


def test_ip_allowlist_database_roundtrip(ip_client) -> None:
    db_client = ip_client
    tid, owner = tenant(db_client)
    assert _set(db_client, tid, owner, ["127.0.0.1/32", "::1/128"]).status_code == 200
    async def read() -> list[str]:
        store = db_client.app.state.store
        async with store.sessions() as session:
            return (await session.execute(select(billing_accounts.c.allowed_cidrs).where(
                billing_accounts.c.tenant_id == tid))).scalar_one()
    assert asyncio.run(read()) == ["127.0.0.1/32", "::1/128"]
    assert db_client.get(f"/v1/tenants/{tid}/ip-allowlist", headers=owner).json()["count"] == 2
    db_client._transport.client = ("::1", 50000)
    assert db_client.get("/v1/spaces", headers=owner).status_code == 200
