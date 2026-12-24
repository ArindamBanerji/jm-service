from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace

import pytest

from jm_hosted.middleware import tenant_rate
from jm_hosted.middleware.tenant_rate import TenantRateLimiter
from tests.p3_helpers import tenant


@pytest.mark.parametrize("plan,limit", [("free", 10), ("starter", 100), ("pro", 1000),
                                        ("business", 5000), ("enterprise", 5000)])
def test_tier_boundary(client, headers, plan, limit):
    client.app.state.fixture_plans = {"tenant-a": plan}
    # Exercise the actual middleware at both sides of the boundary.
    first = client.get("/v1/spaces", headers=headers)
    assert first.status_code == 200 and int(first.headers["X-RateLimit-Limit"]) == limit
    for _ in range(limit - 2):
        if limit <= 100:
            assert client.get("/v1/spaces", headers=headers).is_success
        else:
            client.app.state.tenant_limiter.check("tenant-a", limit, False)
    last = client.get("/v1/spaces", headers=headers)
    assert last.status_code == 200 and last.headers["X-RateLimit-Remaining"] == "0"
    denied = client.get("/v1/spaces", headers=headers)
    assert denied.status_code == 429
    assert denied.json()["limit"] == limit and denied.json()["tier"] == plan
    assert denied.json()["upgrade_url"] and int(denied.headers["Retry-After"]) == denied.json()["retry_after"]
    assert int(denied.headers["X-RateLimit-Reset"]) > 0


def test_sliding_boundary_and_downgrade(monkeypatch):
    now = [0.]
    monkeypatch.setattr(tenant_rate, "time", SimpleNamespace(monotonic=lambda: now[0], time=lambda: 1000+now[0]))
    limiter = TenantRateLimiter()
    for t in [0, 1, 2, 5]:
        now[0] = t
        assert limiter.check("a", 4, False)[0]
    assert limiter.check("a", 2, False) == (False, 0, 57, 1062)
    now[0] = 61.999
    assert not limiter.check("a", 2, False)[0]
    now[0] = 62
    assert limiter.check("a", 2, False)[0]


def test_parallel_requests_share_one_window():
    limiter = TenantRateLimiter()
    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(lambda _: limiter.check("one", 10, False)[0], range(100))) == 10


def test_tier_cache_lifetime(monkeypatch):
    now = [100.]
    monkeypatch.setattr(tenant_rate, "time", SimpleNamespace(monotonic=lambda: now[0]))
    cache = TenantRateLimiter()
    month = date(2026, 1, 1)
    cache.remember_plan("a", month, "pro")
    now[0] += 59.99
    assert cache.inherited_plan("a", month) == "pro"
    assert cache.inherited_plan("b", month) is None
    now[0] = 160
    assert cache.inherited_plan("a", month) is None


def test_live_upgrade_overrides_cached_plan(db_client):
    tid, headers = tenant(db_client)
    assert db_client.get("/v1/spaces", headers=headers).headers["X-RateLimit-Limit"] == "10"
    assert db_client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                          json={"tenant_id": tid, "plan": "starter"}).status_code == 200
    assert db_client.get("/v1/spaces", headers=headers).headers["X-RateLimit-Limit"] == "100"


def test_exempt_calls_do_not_charge_or_block():
    limiter = TenantRateLimiter()
    for _ in range(20):
        assert limiter.check("a", 1, True)[:2] == (True, 1)
    assert limiter.check("a", 1, False)[:2] == (True, 0)
    assert limiter.check("a", 1, True)[:2] == (True, 0)
    assert not limiter.check("a", 1, False)[0]
