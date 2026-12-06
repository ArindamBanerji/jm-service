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
