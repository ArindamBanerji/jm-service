"""Public hosted routes keep their policy when mounted below /jm."""
from __future__ import annotations

from typing import Any, cast

import pytest
from starlette.requests import Request

from types import SimpleNamespace
from jm_hosted.config import Settings
from jm_hosted.middleware.auth import authenticate
from jm_hosted.storage.postgres import PostgresStore


def _request(path: str) -> Request:
    scope: dict[str, Any] = {
        "app": SimpleNamespace(state=SimpleNamespace(settings=Settings())),
        "type": "http", "http_version": "1.1", "method": "GET",
        "scheme": "http", "server": ("testserver", 80), "client": ("127.0.0.1", 1),
        "path": "/jm" + path, "root_path": "/jm", "headers": [],
        "query_string": b"",
    }
    return Request(scope)


@pytest.mark.asyncio
async def test_mounted_health_stays_public() -> None:
    assert await authenticate(_request("/health"), cast(PostgresStore, object())) is None


@pytest.mark.asyncio
async def test_mounted_registration_stays_public() -> None:
    assert await authenticate(_request("/register"), cast(PostgresStore, object())) is None


@pytest.mark.asyncio
async def test_mounted_public_rate_limit_uses_inner_route(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEY_PEPPER", "test-pepper")
    seen: list[str] = []

    class Store:
        async def public_rate_limit(self, path: str, *_args: object) -> bool:
            seen.append(path)
            return True

    assert await authenticate(_request("/v1/auth/register"), cast(PostgresStore, Store())) is None
    assert seen == ["/v1/auth/register"]


def test_exemption_uses_the_whole_configured_prefix() -> None:
    from jm_hosted.auth import is_exempt

    assert is_exempt("test-prefix-alpha-key", {" test-prefix-alpha "})
    assert not is_exempt("test-prefix-beta-key", {"test-prefix-alpha"})
    assert not is_exempt("unlisted", {" ", ""})


@pytest.mark.parametrize(("key", "configured", "matches"), [
    ("jm_sk_Example7-long-key", " Example7 ", True),
    ("jm_sk_Example7-long-key", "jm_sk_Example7", True),
    ("Example7-long-key", "Example7", True),
    ("Example7-long-key", "jm_sk_Example7", False),
    ("jm_sk_Example7-long-key", "example7", False),
    ("jm_sk_Example7-long-key", "Example7-long-other", False),
    ("jm_sk_Example7-long-key", "jm_sk_", False),
    ("jm_sk_", "", False),
])
def test_exemption_prefix_formats(key: str, configured: str, matches: bool) -> None:
    from jm_hosted.auth import is_exempt

    assert is_exempt(key, {configured}) is matches


def test_binding_cache_expiry_eviction_and_changed_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.middleware.auth import BindingCache

    now = 0.0
    monkeypatch.setattr("jm_hosted.middleware.auth.monotonic", lambda: now)
    cache = BindingCache(maximum=2)
    first, second, third = ("tenant", "a"), ("tenant", "b"), ("tenant", "c")
    cache.put(first, "agent", "space")
    cache.put(second, "agent", "space")
    now = 59.0
    assert cache.get(first, "agent") == "space"
    cache.put(third, "agent", "space")
    assert cache.get(second, "agent") is None
    assert cache.get(third, "other") is None
    now = 60.0
    assert cache.get(first, "agent") is None


def test_binding_cache_tracks_live_grants(db_client, monkeypatch) -> None:
    from tests.p3_helpers import space, tenant
    from tests.test_scoring_scale import _sql

    state = db_client.app.state
    monkeypatch.setattr(state, "settings", state.settings.model_copy(update={"jm_v3_agents": True}))
    tid, owner = tenant(db_client)
    sid = space(db_client, owner)
    url = f"/v1/spaces/{sid}"
    key = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"}).json()
    headers = {"Authorization": "Bearer " + key["api_key"]}

    def admitted() -> None:
        # The empty body reaches validation only after admission succeeds.
        response = db_client.post(url + "/score", headers=headers, json={})
        assert response.status_code == 422 and response.json()["stage"] == "validation"

    admitted()
    created = db_client.post(url + "/agents", headers=owner, json={"name": "reader", "allowed_categories": ["routine"]})
    assert created.status_code == 201, created.text
    agent = created.json()
    path = url + "/agents/" + agent["agent_id"]
    bound = db_client.post(path + "/credentials", headers=owner, json={"key_id": key["key_id"]})
    assert bound.status_code == 201, bound.text
    first = _sql(db_client, admitted)
    second = _sql(db_client, admitted)
    assert sum("SELECT AGENT_CREDENTIALS.SPACE_ID" in sql for sql in first) == 1
    assert not any("SELECT AGENT_CREDENTIALS.SPACE_ID" in sql for sql in second)
    retired = db_client.patch(path, headers=owner, json={"expected_revision": agent["revision"], "status": "retired"})
    assert retired.status_code == 200, retired.text
    denied = db_client.post(url + "/score", headers=headers, json={})
    assert denied.status_code == 403 and denied.json()["stage"] == "auth"
