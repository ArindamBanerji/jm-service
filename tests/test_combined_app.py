"""The combined ASGI app exposes JM paths without hiding DLJ routes."""

import asyncio

import httpx
from fastapi.responses import JSONResponse

import combined_app
from jm_hosted.main import app as jm_app
from jm_service import app as dlj_app


def test_jm_routes_are_prefixed_and_dlj_stays_mounted() -> None:
    paths = set(combined_app.app.openapi()["paths"])
    expected = {"/jm" + path for path in jm_app.openapi()["paths"]
                if path == "/health" or path.startswith("/v1/")}
    assert expected == paths
    assert "/jm/health" in paths
    assert getattr(combined_app.app.routes[-1], "app", None) is dlj_app


def test_jm_and_dlj_routes_respond_in_process(monkeypatch) -> None:
    monkeypatch.setattr(combined_app.app.state, "store", None)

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

    async def deny(request, candidate):
        assert candidate is store
        seen.append((request.scope["path"], request.scope["root_path"]))
        return JSONResponse({"detail": "Invalid API key"}, status_code=401)

    monkeypatch.setattr(combined_app, "authenticate", deny)

    async def check() -> None:
        transport = httpx.ASGITransport(app=combined_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/jm/v1/spaces")
            assert response.status_code == 401
        assert seen == [("/jm/v1/spaces", "/jm")]

    asyncio.run(check())


def test_jm_authenticated_state_reaches_router(monkeypatch) -> None:
    store = object()
    monkeypatch.setattr(combined_app.app.state, "store", store)

    async def allow(request, candidate):
        assert candidate is store
        request.state.tenant_id = "tenant-a"
        request.state.key_role = "owner"
        return None

    async def list_spaces(candidate, tenant, limit):
        assert candidate is store
        assert tenant == "tenant-a"
        assert limit == 50
        return {"items": [], "next_cursor": None}

    monkeypatch.setattr(combined_app, "authenticate", allow)
    monkeypatch.setattr(combined_app.spaces.flows, "list_spaces", list_spaces)

    async def check() -> None:
        transport = httpx.ASGITransport(app=combined_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/jm/v1/spaces")
            assert response.status_code == 200
            assert response.json() == {"items": [], "next_cursor": None}

    asyncio.run(check())
