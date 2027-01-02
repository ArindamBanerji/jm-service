"""Check dispatch, isolation and feature discovery on the Railway entry point."""
from collections import Counter
from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

import combined_app
from jm_hosted import routers
from jm_hosted.main import create_app


def test_router_operation_parity():
    routes = [r for r in iter_route_contexts(combined_app.app.routes)
              if isinstance(r.original_route, APIRoute)]
    counts = Counter((method, r.path_format) for r in routes for method in (r.methods or ()))
    assert all(n == 1 for n in counts.values()), counts.most_common(5)
    mounted = {(r.endpoint, method, r.path) for r in routes for method in (r.methods or ())}
    for mod in iter_modules(routers.__path__):
        module = import_module(f"{routers.__name__}.{mod.name}")
        prefix = {"dashboard": "/jm/v1/dashboard", "mcp": "/jm/v1/mcp", "health": "/jm",
                  "register": "/jm", "integrations": "/jm", "pricing": ""}.get(mod.name, "/jm/v1")
        assert module.router.routes, mod.name
        for route in module.router.routes:
            for method in route.methods:
                assert (route.endpoint, method, prefix + route.path) in mounted


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    state = create_app(in_memory=True).state
    state.fixture_plans = {"tenant-a": "business"}
    state.entity_feature_tenants.add("tenant-a")
    monkeypatch.setattr(combined_app.app, "state", state)
    session = TestClient(combined_app.app, headers={"X-API-Key": "demo-owner-a"})
    yield session
    session.close()


@pytest.fixture
def space(client):
    response = client.post("/jm/v1/spaces", json={"name": "route-test", "categories": ["routine"],
        "actions": ["do", "wait"], "factors": ["age"], "oracle_policy": "fixture"})
    assert response.status_code == 201, response.text
    return "/jm/v1/spaces/" + response.json()["id"]


def test_feature_routes(client, space):
    # The hosted lifespan reinitializes shared state after the fixture sets it.
    client.app.state.fixture_plans = {"tenant-a": "business"}
    for path in ("capital", "transfer", "counterfactual", "dashboard", "dashboard/timeline",
                 "dashboard/overview", "dashboard/accuracy-by-category", "dashboard/recent-decisions",
                 "dashboard/gate-timeline", "dream/status", "feedback", "entities"):
        result = client.get(f"{space}/{path}")
        assert result.status_code == 200, (path, result.text)
    assert client.get("/jm/v1/qualification").json()["items"][0]["space_id"] == space.split("/")[-1]
    assert client.get("/jm/v1/connectors").status_code == 200


def test_scoped_entities_and_importance(client, space):
    created = client.post(space + "/entities", json={"entity_type": "project", "display_name": "Demo"})
    assert created.status_code == 201, created.text
    entity = created.json()["id"]
    assert client.get(space + "/entities").json()["items"][0]["id"] == entity
    result = client.get(space + f"/entities/{entity}/importance", params={"category": "routine"})
    assert result.status_code == 200, result.text
    assert result.json()["entity_id"] == entity
    assert client.get(space + "/entities", headers={"X-API-Key": "demo-owner-b"}).json()["items"] == []


def test_event_space_ownership(client, space):
    result = client.post(space + "/events", json={"type": "meeting_completed"})
    assert result.status_code == 202, result.text
    assert result.json()["normalized_shape"]["space_id"] == space.split("/")[-1]
    result = client.post(space + "/events", json={"space_id": str(uuid4())})
    assert result.status_code == 422
    assert client.post(space + "/events", json={}, headers={"X-API-Key": "demo-owner-b"}).status_code == 404


def test_mcp_and_pricing(client):
    result = client.get("/jm/v1/mcp/tools")
    assert "jm_score" in {tool["name"] for tool in result.json()["tools"]}
    assert client.get("/jm/pricing/api").json()["tiers"]
    assert client.get("/jm/pricing").status_code == 200


def test_operator_provisioning_stays_protected(client):
    result = client.post("/jm/v1/tenants", json={"email": "owner@example.test", "zdr": False})
    assert result.status_code == 401


def test_database_auth_and_cors(monkeypatch):
    state = combined_app.app.state
    monkeypatch.setattr(state, "settings", state.settings.model_copy(
        update={"cors_origins": ["https://dashboard.example"]}))
    monkeypatch.setattr(combined_app.app, "middleware_stack", None)
    monkeypatch.setattr(combined_app.app.state, "store", object())
    client = TestClient(combined_app.app)
    origin = {"Origin": "https://dashboard.example"}
    for path in ("mcp/tools", "agents", "qualification", "audit", "ip-allowlist", "connectors"):
        response = client.get("/jm/v1/" + path, headers=origin)
        assert response.status_code == 401
        assert response.headers["access-control-allow-origin"] == origin["Origin"]
    preflight = {**origin, "Access-Control-Request-Method": "GET",
                 "Access-Control-Request-Headers": "authorization"}
    assert client.options("/jm/v1/mcp/tools", headers=preflight).status_code == 200
    scan_preflight = {**origin, "Access-Control-Request-Method": "POST",
                      "Access-Control-Request-Headers": "authorization,content-type,idempotency-key,prefer"}
    assert client.options("/jm/v1/spaces/example/expertise/scan", headers=scan_preflight).status_code == 200
    assert "access-control-allow-origin" not in client.options("/v1/health", headers=preflight).headers


def test_durable_routes_use_request_tenant(monkeypatch, tmp_path):
    import asyncio
    from alembic import command
    from alembic.config import Config
    from jm_hosted.config import Settings
    from jm_hosted.storage.postgres import PostgresStore

    monkeypatch.chdir(Path(__file__).resolve().parents[1] / "hosted")
    monkeypatch.syspath_prepend(str(Path.cwd()))
    url = "sqlite:///" + (tmp_path / "route-test.db").as_posix()
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ZDR_MASTER_KEY", "k" * 32)
    monkeypatch.setenv("KEY_PEPPER", "route-test-pepper")
    monkeypatch.setenv("OPERATOR_TOKEN", "route-test-operator")
    command.upgrade(Config("alembic.ini"), "head")
    settings = Settings(jm_v3_agents=True, jm_v3_propagation=True, entity_features_enabled=True)
    store = PostgresStore(url, settings=settings)
    state = create_app(store=store, settings=settings).state
    monkeypatch.setattr(combined_app.app, "state", state)
    client = TestClient(combined_app.app)
    try:
        def owner():
            created = client.post("/jm/v1/tenants", json={"email": f"{uuid4()}@example.test"},
                                  headers={"Authorization": "Bearer route-test-operator"})
            assert created.status_code == 201, created.text
            return {"Authorization": "Bearer " + created.json()["owner_key"]}

        a, b = owner(), owner()
        result = client.post("/jm/v1/spaces", headers=a, json={"name": "test", "categories": ["routine"],
            "actions": ["do", "wait"], "factors": ["age"], "oracle_policy": "fixture"})
        assert result.status_code == 201, result.text
        sid = result.json()["id"]
        base = "/jm/v1/spaces/" + sid
        result = client.post("/jm/v1/agents", params={"space_id": sid}, headers=a, json={"name": "smoke"})
        assert result.status_code == 201, result.text
        assert client.get("/jm/v1/agents", headers=a).json()["items"][0]["name"] == "smoke"
        assert client.get("/jm/v1/agents", headers=b).json()["items"] == []
        for path in ("/jm/v1/audit", "/jm/v1/ip-allowlist", base + "/propagation"):
            result = client.get(path, headers=a)
            assert result.status_code == 200, (path, result.text)
        entity = client.post(base + "/entities", headers=a, json={"entity_type": "project", "display_name": "Demo"})
        assert entity.status_code == 201, entity.text
        result = client.get(base + "/importance/" + entity.json()["id"], headers=a, params={"category": "routine"})
        assert result.status_code == 200, result.text
        assert client.get(base + "/dashboard", headers=b).status_code == 404
        assert client.get(base + "/webhooks", headers=a).status_code == 403
        assert client.get(base + "/jev", headers=a).status_code == 403
        admission = AsyncMock(return_value=False)
        monkeypatch.setattr(store, "rate_limit", admission)
        for path in (base + "/capital", "/jm/v1/mcp/tools", "/jm/v1/connectors"):
            limited = client.get(path, headers=a)
            assert limited.status_code == 429
            assert limited.headers["Retry-After"] == "60"
        assert admission.await_count == 3
    finally:
        client.close()
        asyncio.run(store.close())
