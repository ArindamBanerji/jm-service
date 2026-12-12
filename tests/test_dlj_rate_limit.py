"""DLJ API budgets apply to every route and track the credential tier."""
import hashlib

import pytest
from sqlalchemy import update

from db.models import ApiKey
from tests.harness.conftest import anyio_backend, db_engine, factory, wire  # noqa: F401


@pytest.mark.anyio
async def test_dlj_rate_limit_applied(wire) -> None:
    replies = [await wire.client.get("/v1/projects") for _ in range(61)]
    assert all(reply.status_code == 200 for reply in replies[:60])
    assert replies[-1].status_code == 429
    assert int(replies[-1].headers["retry-after"]) > 0


@pytest.mark.anyio
@pytest.mark.parametrize("method,suffix", [("GET", ""), ("POST", "/labels/batch")])
async def test_anonymous_projects_share_route_budget(wire, method, suffix) -> None:
    headers = {"X-Api-Key": "invalid"}
    for remaining, project in [(59, "00000000-0000-4000-8000-000000000001"),
                               (58, "00000000-0000-4000-8000-000000000002")]:
        response = await wire.client.request(method, f"/v1/projects/{project}{suffix}",
                                             headers=headers, json={} if suffix else None)
        assert response.status_code == 401
        assert int(response.headers["x-ratelimit-remaining"]) == remaining


@pytest.mark.anyio
async def test_dlj_rate_limit_headers(wire) -> None:
    response = await wire.client.get("/v1/projects")
    assert response.status_code == 200
    assert int(response.headers["x-ratelimit-limit"]) == 60
    assert int(response.headers["x-ratelimit-remaining"]) == 59
    assert int(response.headers["x-ratelimit-reset"]) > 0


@pytest.mark.anyio
async def test_dlj_rate_limit_is_per_key(wire) -> None:
    first = await wire.client.get("/v1/projects")
    second_key = await wire.factory.user("another-tenant")
    second = await wire.client.get("/v1/projects", headers={"X-Api-Key": second_key})
    assert first.status_code == second.status_code == 200
    assert first.headers["x-ratelimit-remaining"] == second.headers["x-ratelimit-remaining"] == "59"


@pytest.mark.anyio
async def test_dlj_media_route_uses_same_key_budget(wire) -> None:
    project = await wire.request("POST", "/v1/projects", status=201, json={
        "name": "Rate test", "public_domain_id": "rate-test", "categories": ["A"],
        "factors": ["quality", "difficulty"], "actions": ["approve", "reject"]})
    response = await wire.request("POST", f"/v1/projects/{project.json()['id']}/labels/batch",
                                  json={"request_key": "rate-test-1", "items": [{
                                      "label_id": "one", "category": "A", "text": "Test",
                                      "factors": {"quality": .8, "difficulty": .2}}]})
    assert int(response.headers["x-ratelimit-limit"]) == 60
    assert int(response.headers["x-ratelimit-remaining"]) == 58


@pytest.mark.anyio
async def test_dlj_media_route_invalid_keys_share_ip_budget(wire) -> None:
    project = await wire.request("POST", "/v1/projects", status=201, json={
        "name": "Rate test", "public_domain_id": "rate-test", "categories": ["A"],
        "factors": ["quality", "difficulty"], "actions": ["approve", "reject"]})
    path = f"/v1/projects/{project.json()['id']}/labels/batch"
    body = {"request_key": "rate-test-2", "items": [{"label_id": "one", "category": "A",
            "text": "Test", "factors": {"quality": .8, "difficulty": .2}}]}
    replies = [await wire.client.post(path, headers={"X-Api-Key": "invalid"}, json=body)
               for _ in range(61)]
    assert all(reply.status_code == 401 for reply in replies[:60])
    assert replies[-1].status_code == 429
    assert int(replies[-1].headers["retry-after"]) > 0


@pytest.mark.anyio
@pytest.mark.parametrize("tier,expected", [
    ("starter", 60), ("professional", 300), ("business", 600), ("scale", 1200), ("enterprise", 600),
])
async def test_dlj_rate_limit_per_tier(wire, tier: str, expected: int) -> None:
    digest = hashlib.sha256(wire.client.headers["x-api-key"].encode()).hexdigest()
    async with wire.factory.sessions.begin() as session:
        await session.execute(update(ApiKey).where(ApiKey.key_hash == digest).values(tier=tier))
    response = await wire.client.get("/v1/projects")
    assert response.status_code == 200
    assert int(response.headers["x-ratelimit-limit"]) == expected
    assert int(response.headers["x-ratelimit-remaining"]) == expected - 1
