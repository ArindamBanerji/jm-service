"""The combined ASGI app exposes JM paths without hiding DLJ routes."""

import asyncio
import json
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
from fastapi.responses import JSONResponse

import combined_app
from jm_hosted.middleware.fence import check as check_fence
from jm_hosted.main import app as jm_app
from jm_service import app as dlj_app


def test_brain_shell_and_docs_load_before_tenant_sign_in(monkeypatch, tmp_path) -> None:
    (tmp_path / "index.html").write_text("<title>Enterprise Brain</title>", encoding="utf-8")
    monkeypatch.setattr(combined_app, "brain_dist", tmp_path)
    monkeypatch.setattr(combined_app.app.state, "store", None)
    monkeypatch.setattr(combined_app.app.state, "in_memory", True)

    async def check() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=combined_app.app),
                                     base_url="http://test") as client:
            for path in ("/jm/brain/", "/jm/brain/spaces/test-id/expert", "/jm/brain/spaces/test-id/entities"):
                response = await client.get(path)
                assert response.status_code == 200
                assert response.text == "<title>Enterprise Brain</title>"
            assert (await client.get("/jm/brain/assets/missing.js")).status_code == 404
            assert (await client.get("/docs/quickstart")).headers["location"] == "/docs/quickstart.html"
            assert (await client.get("/jm/pricing/api")).status_code == 200
            assert "/jm/openapi.json" in (await client.get("/jm/docs")).text
            paths = (await client.get("/jm/openapi.json")).json()["paths"]
            assert "/jm/v1/spaces" in paths
            root = "/jm/brain/api/integrations"
            assert {p for p in paths if p.startswith(root)} == {
                root, root + "/{framework}/runs", root + "/{framework}/runs/{run_id}/export"}
            assert (await client.get("/jm/v1/spaces")).status_code == 401
            assert (await client.get("/jm/brain/integrations")).text == "<title>Enterprise Brain</title>"
            assert (await client.get("/jm/brain/api/integrations")).status_code == 401

    asyncio.run(check())


def test_fence_body_reaches_score_through_combined_middleware(monkeypatch) -> None:
    store = MagicMock()
    session = store.sessions.return_value.__aenter__.return_value
    session.scalar.return_value = None
    monkeypatch.setattr(combined_app.app.state, "store", store)

    async def authenticate(request, candidate, **kwargs):
        request.state.tenant_id = "tenant-a"
        request.state.key_role = "verifier"
        return await check_fence(request)

    monkeypatch.setattr("jm_hosted.middleware.auth.authenticate", authenticate)

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=combined_app.app),
                                     base_url="http://test") as client:
            entity = str(uuid4())
            async def chunks():
                yield b'{"reference":{"reference_id":"case-1"},"category":"routine",'
                yield json.dumps({"entity_id": entity}).encode()[1:]

            async def send():
                return await asyncio.wait_for(client.post(
                    f"/jm/v1/spaces/{uuid4()}/score", content=chunks(),
                    headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid4())}),
                    timeout=2)

            response = await send()
            assert response.status_code == 403
            assert response.json()["detail"] == "Insufficient key role"
            assert session.scalar.await_args.args[1]["entity"] == entity
            session.scalar.return_value = 1
            assert (await send()).status_code == 410

    asyncio.run(check())


def test_jm_routes_are_prefixed_and_dlj_stays_mounted() -> None:
    paths = set(combined_app.app.openapi()["paths"])
    expected = {"/jm" + path for path in jm_app.openapi()["paths"]
                if path in {"/health", "/register"} or path.startswith(("/health/", "/v1/", "/brain/api/"))}
    expected.update(path for path in jm_app.openapi()["paths"] if path.startswith("/jm/pricing"))
    assert expected == paths
    assert "/jm/health" in paths
    assert "/jm/register" in paths
    assert getattr(combined_app.app.routes[-1], "app", None) is dlj_app


def test_jm_and_dlj_routes_respond_in_process(monkeypatch) -> None:
    monkeypatch.setattr(combined_app.app.state, "store", None)
    monkeypatch.setattr(combined_app.app.state, "in_memory", True)

    async def check() -> None:
        transport = httpx.ASGITransport(app=combined_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            jm = await client.get("/jm/health")
            assert jm.status_code == 200
            assert jm.json()["status"] == "ok"
            spaces = await client.get("/jm/v1/spaces", headers={"X-API-Key": "demo-owner-a"})
            assert spaces.status_code == 200
            dlj = await client.get("/v1/health")
            assert dlj.status_code != 404

    asyncio.run(check())


def test_jm_authentication_still_guards_included_routes(monkeypatch) -> None:
    store = object()
    monkeypatch.setattr(combined_app.app.state, "store", store)
    seen = []

    async def deny(request, candidate, *, route_prefix):
        assert candidate is store
        seen.append((request.scope["path"], route_prefix))
        return JSONResponse({"detail": "Invalid API key"}, status_code=401)

    monkeypatch.setattr("jm_hosted.middleware.auth.authenticate", deny)

    async def check() -> None:
        transport = httpx.ASGITransport(app=combined_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/jm/v1/spaces")
            assert response.status_code == 401
        assert seen == [("/jm/v1/spaces", "/jm")]

    asyncio.run(check())


def test_public_jm_registration_reaches_combined_route(monkeypatch) -> None:
    monkeypatch.setattr(combined_app.app.state, "store", object())

    async def provision(_request, email, zdr, *, key_prefix=""):
        assert email == "new@example.com" and zdr is False and key_prefix == "jm_sk_"
        return "11111111-1111-4111-8111-111111111111", "jm_sk_fixture"

    async def not_registered(_request, email):
        assert email == "new@example.com"
        return False

    monkeypatch.setattr(combined_app.register, "provision_owner", provision)
    monkeypatch.setattr(combined_app.register, "_email_registered", not_registered)

    async def check() -> None:
        transport = httpx.ASGITransport(app=combined_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/jm/register", json={"email": "new@example.com"})
            assert response.status_code == 201, response.text
            assert response.json() == {
                "api_key": "jm_sk_fixture",
                "tenant_id": "11111111-1111-4111-8111-111111111111",
                "tier": "free", "decisions_per_month": 10_000, "spaces": 1,
            }

    asyncio.run(check())


def test_jm_authenticated_state_reaches_router(monkeypatch) -> None:
    store = object()
    monkeypatch.setattr(combined_app.app.state, "store", store)

    async def allow(request, candidate, *, route_prefix):
        assert candidate is store
        request.state.tenant_id = "tenant-a"
        request.state.key_role = "owner"
        return None

    async def list_spaces(candidate, tenant, limit, cursor, as_of):
        assert candidate is store
        assert tenant == "tenant-a"
        assert limit == 50
        assert cursor is None and as_of is None
        return {"items": [], "next_cursor": None}

    monkeypatch.setattr("jm_hosted.middleware.auth.authenticate", allow)
    monkeypatch.setattr(combined_app.spaces.flows, "list_spaces", list_spaces)

    async def check() -> None:
        transport = httpx.ASGITransport(app=combined_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/jm/v1/spaces")
            assert response.status_code == 200
            assert response.json() == {"items": [], "next_cursor": None}

    asyncio.run(check())


def test_dlj_structured_access_log_is_safe_and_jm_is_not_duplicated(monkeypatch, caplog) -> None:
    monkeypatch.setattr(combined_app.app.state, "store", None)
    monkeypatch.setattr(combined_app.app.state, "in_memory", True)

    async def check() -> None:
        transport = httpx.ASGITransport(app=combined_app.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                "/v1/labels/private@example.com/pending?token=query-secret",
                headers={"Authorization": "Bearer header-secret"})
            entries = [record for record in caplog.records if record.name == "dlj.telemetry"]
            assert len(entries) == 1
            event = json.loads(entries[0].message)
            assert event == {"event": "request_complete",
                             "endpoint": "/v1/labels/{domain_id}/pending",
                             "method": "GET", "status_code": response.status_code,
                             "latency_ms": event["latency_ms"]}
            assert event["latency_ms"] >= 0
            assert all(secret not in entries[0].message for secret in
                       ("private@example.com", "query-secret", "header-secret"))

            caplog.clear()
            public = await client.get("/openapi.json?email=another@example.com")
            assert public.status_code == 200
            public_entries = [record for record in caplog.records if record.name == "dlj.telemetry"]
            assert len(public_entries) == 1
            public_event = json.loads(public_entries[0].message)
            assert public_event["endpoint"] == "/openapi.json"
            assert public_event["status_code"] == 200
            assert "another@example.com" not in public_entries[0].message

            caplog.clear()
            await client.get("/jm/health")
            assert not [record for record in caplog.records if record.name == "dlj.telemetry"]
            assert not [record for record in caplog.records if record.name == "jm_hosted.telemetry"]
            await client.get("/jm/v1/spaces")
            assert len([record for record in caplog.records if record.name == "jm_hosted.telemetry"]) == 1

            caplog.clear()
            await client.get("/v1/health")
            assert not [record for record in caplog.records if record.name == "dlj.telemetry"]

    with caplog.at_level("INFO"):
        asyncio.run(check())
