"""Release checks for provider dispatch, worker readiness and discovery routes."""

from time import monotonic, sleep
from typing import Any
from uuid import uuid4
import json
import re

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from typing import cast
from sqlalchemy import create_engine, select, update

from jm_hosted.db.models import brain_jobs, expertise_capacity, expertise_scans
from jm_hosted.safety import extractor_destination
from tests.p3_helpers import space, tenant
from tests.test_async_scan import engine_call
from tests.test_brain_engine import queued_pilot as queued_pilot, submit
from tests.test_expertise_policy import expertise_desk as expertise_desk
from tests.test_expertise_scan import Pilot, expertise_pilot as expertise_pilot
from tests.test_extractor_registry import Registry, registry as registry
from tests.test_replay_fix import rows
from tests.test_webhook_adapter import RESULT, response, transport


@pytest.mark.parametrize("setting", ["jm_extractor_registration_daily_calls", "jm_extractor_tenant_daily_calls"])
def test_probe_budget_counts_attempts_and_cache_hits(
    registry: Registry, monkeypatch: pytest.MonkeyPatch, setting: str,
) -> None:
    reg = registry.register()
    registry.provision()
    desk = registry.d
    monkeypatch.setattr(desk.state, "settings", desk.state.settings.model_copy(update={setting: 1}))
    calls: list[str] = []

    def answer(req: httpx.Request) -> httpx.Response:
        calls.append(req.method)
        return response(b"")

    transport(monkeypatch, answer)
    assert registry.health()["ok"]
    assert registry.health()["ok"]
    desk.state.extractor_health_cache.clear()
    refused = desk.client.get(registry.url + "/remote/health", headers=desk.headers)
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) > 0
    assert calls == ["HEAD"]
    bucket = "ext:" + reg["registration_id"].replace("-", "")
    assert [r["used"] for r in rows(desk, expertise_capacity) if r["bucket"] == bucket] == [1]


def test_stopped_worker_fails_deep_readiness(queued_pilot: Pilot) -> None:
    desk = queued_pilot.d
    engine_call(queued_pilot, "stop")
    assert desk.client.get("/health").status_code == 200
    result = desk.client.get("/health/deep", headers=desk.headers)
    assert result.status_code == 503 and result.json()["stage"] == "brain_engine"
    assert result.json()["brain_engine"]["healthy"] is False


def test_tools_discovery_lists_named_schemas(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    result = db_client.get("/v1/mcp/tools", headers=headers)
    assert result.status_code == 200
    tools = result.json()["tools"]
    assert tools and len({t["name"] for t in tools}) == len(tools)
    assert all(t["description"] for t in tools)


@pytest.mark.parametrize("path", ["/v1/mcp/tools", "/v1/audit"])
def test_discovery_and_audit_require_identity(db_client: TestClient, path: str) -> None:
    assert db_client.get(path).status_code == 401


def test_audit_cursor_and_limit(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    result = db_client.get("/v1/audit?after=0&limit=1", headers=headers)
    assert result.status_code == 200 and len(result.json()["items"]) <= 1
    assert "next_cursor" in result.json()
    assert db_client.get("/v1/audit?after=-1", headers=headers).status_code == 422


class TestQueuedDispatch:
    @pytest.fixture
    def pilot(self, queued_pilot: Pilot) -> Pilot:
        return queued_pilot

    def test_erased_preview_fences_external_dispatch(
        self, pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        reg = registry.register()
        registry.provision()
        pilot.bundle.update(extractor="remote", registration_id=reg["registration_id"],
                            registration_revision=2, provider_region="us", provider_retention_days=0)
        engine_call(pilot, "stop")
        result = submit(pilot, {**pilot.body(), "extractor": "remote"})
        assert result.status_code == 202
        scan_id = result.json()["scan_id"]
        assert pilot.d.url
        database = create_engine(pilot.d.url)
        resolve = extractor_destination.resolve

        async def revoke_before_send(url: str) -> Any:
            target = await resolve(url)
            with database.begin() as conn:
                conn.execute(update(expertise_scans).filter_by(id=scan_id).values(status="expired", payload=None))
            return target

        calls: list[str] = []

        def answer(req: httpx.Request) -> httpx.Response:
            calls.append(req.method)
            return response(b"{}")

        transport(monkeypatch, answer)
        monkeypatch.setattr(extractor_destination, "resolve", revoke_before_send)
        try:
            engine_call(pilot, "start")
            # The erased preview may be hidden by the public status endpoint.
            deadline = monotonic() + 10
            while monotonic() < deadline:
                with database.connect() as conn:
                    state = conn.scalar(select(brain_jobs.c.status).filter_by(job_type="scan"))
                if state == "failed":
                    break
                sleep(0.05)
            assert state == "failed"
            assert calls == []
            assert not any(row["bucket"].startswith("ext:") for row in rows(pilot.d, expertise_capacity))
        finally:
            database.dispose()

def test_plugin_replay_binds_version_revision_and_request_key(
    pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch,
) -> None:
    reg = registry.register()
    registry.provision()
    pilot.bundle.update(extractor="remote", registration_id=reg["registration_id"],
                        registration_revision=2, provider_region="us", provider_retention_days=0)
    calls: list[str] = []

    def answer(req: httpx.Request) -> httpx.Response:
        calls.append(req.method)
        return response(json.dumps(RESULT).encode())

    transport(monkeypatch, answer)
    source = {**pilot.body(), "extractor": "remote"}
    first = pilot.scan(source)
    alias = str(uuid4())
    replay = pilot.send(source, alias)
    assert replay.json()["scan_id"] == first["scan_id"] and calls == ["POST"]
    conflict = pilot.send({**source, "source_version": 2}, alias)
    assert conflict.status_code == 409
    changed = {**pilot.body(pilot.row(0.8)), "extractor": "remote"}
    assert pilot.send(changed).status_code == 409 and calls == ["POST"]
    pilot.bundle["version"] = "reviewed-new-revision"
    assert pilot.scan(source)["scan_id"] != first["scan_id"]
    assert calls == ["POST", "POST"]


def test_space_deletion_preserves_only_anonymous_daily_provider_usage(
    registry: Registry, monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry.register()
    registry.provision()
    transport(monkeypatch, lambda req: response(b""))
    assert registry.health()["ok"]
    desk = registry.d
    assert desk.client.delete(desk.base, headers=desk.headers).status_code == 204
    assert [(r["bucket"], r["used"]) for r in rows(desk, expertise_capacity)] == [("external-total", 1)]

@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer removed-fixture-key"}],
                         ids=["anonymous", "unrecognized"])
def test_tenant_api_admission_contract(db_client: TestClient, headers: dict[str, str]) -> None:
    """Every ordinary tenant operation must reject the request before processing its input."""
    dedicated_admission = {
        "/v1/health", "/v1/tenants", "/v1/auth/register", "/v1/auth/recover",
        "/v1/auth/recover/confirm", "/v1/admin/set-tier", "/v1/admin/logs",
        "/v1/admin/log-drain", "/v1/billing/events",
    }
    tested: set[tuple[str, str]] = set()
    for route in iter_route_contexts(cast(FastAPI, db_client.app).routes):
        path = route.path_format
        if not path or not isinstance(route.original_route, APIRoute) or not path.startswith("/v1/") or path in dedicated_admission:
            continue
        target = re.sub(r"{[^}]+}", "00000000-0000-4000-8000-000000000001", path)
        for method in route.methods or ():
            response = db_client.request(method, target, headers=headers)
            assert response.status_code == 401, (method, path, response.status_code)
            assert response.json()["stage"] == "auth", (method, path)
            tested.add((method, path))
    assert ("POST", "/v1/spaces/{space_id}/expertise/scan") in tested
    assert ("GET", "/v1/spaces/{space_id}/extractors/{name}/health") in tested

def test_exempt_credentials_are_redacted_from_settings_representation() -> None:
    from jm_hosted.config import Settings
    settings = Settings(jm_rate_limit_exempt_keys={"fixture-exemption-only"})
    assert settings.jm_rate_limit_exempt_keys == {"fixture-exemption-only"}
    assert "fixture-exemption-only" not in repr(settings)
    assert "fixture-exemption-only" not in str(settings)

@pytest.mark.parametrize("path", [
    "dashboard", "dashboard/overview", "dashboard/accuracy-by-category", "dashboard/recent-decisions",
    "dashboard/gate-timeline", "dashboard/timeline",
])
def test_scoped_dashboard_views_match_canonical_handler(db_client: TestClient, path: str) -> None:
    _, headers = tenant(db_client)
    sid = space(db_client, headers)
    scoped = db_client.get(f"/v1/spaces/{sid}/{path}", headers=headers)
    alias = {"dashboard": "dashboard/overview", "dashboard/timeline": "dashboard/gate-timeline"}.get(path, path)
    canonical = db_client.get("/v1/" + alias, params={"space_id": sid}, headers=headers)
    assert scoped.status_code == canonical.status_code == 200
    payload = scoped.json()
    assert payload == canonical.json()
    assert (payload["space"]["id"] if alias == "dashboard/overview" else payload["space_id"]) == sid
    _, outsider = tenant(db_client)
    assert db_client.get(f"/v1/spaces/{sid}/{path}", headers=outsider).status_code == 404

def test_stalled_scheduler_is_reported_even_if_queue_is_queryable(queued_pilot: Pilot) -> None:
    from datetime import timedelta
    from jm_hosted.timing import server_now
    desk = queued_pilot.d
    engine = desk.state.brain_engine
    assert desk.client.get("/health/deep", headers=desk.headers).status_code == 200
    engine.last_schedule = server_now() - timedelta(minutes=5)
    result = desk.client.get("/health/deep", headers=desk.headers)
    assert result.status_code == 503
    metrics = result.json()["brain_engine"]
    assert metrics["last_poll"] and metrics["last_heartbeat"]
    assert metrics["last_schedule"] and metrics["healthy"] is False
