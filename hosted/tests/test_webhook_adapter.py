"""Pinned webhook delivery with a controlled resolver and transport."""

import asyncio
import json
from typing import Any
from collections.abc import Callable

import httpx
import pytest

from tests.test_brain_engine import queued_pilot as queued_pilot
from tests.test_expertise_scan import Pilot
from tests.test_extractor_registry import Registry, registry as registry
from jm_hosted.scoring.external_adapters import WebhookExtractor
from jm_hosted.scoring.expertise_extraction import FieldValue
from jm_hosted.scoring.extractor_adapters import ExtractorInfo, Rows

ROWS: Rows = ((FieldValue("risk", 0.3, "ratio"),),)
RESULT = {
    "candidates": [
        {"locator": 0, "fields": [{"name": "risk", "value": 0.3, "unit": "ratio"}]}
    ]
}


def webhook() -> WebhookExtractor:
    return WebhookExtractor(
        ExtractorInfo(
            name="remote", version="1.0.0", kind="webhook", formats=("text",)
        ),
        destination="https://93.184.216.34/extract",
        token="fixture",
        factors=("risk",),
        source=["risk=0.3 ratio"],
    )


def transport(monkeypatch: pytest.MonkeyPatch, handler: Callable[..., Any]) -> None:
    factory = httpx.AsyncClient

    def create(**kw: Any) -> httpx.AsyncClient:
        assert not kw["trust_env"] and not kw["follow_redirects"]
        assert kw["timeout"].connect == 5
        return factory(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(httpx, "AsyncClient", create)


def response(data: bytes, status: int = 200) -> httpx.Response:
    return httpx.Response(status, stream=httpx.ByteStream(data))


def test_webhook_extract_valid_response(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method == "POST" and req.headers["Authorization"] == "Bearer fixture"
        body = json.loads(req.content)
        assert body["schema"]["factors"] == ["risk"] and body["source"] == [
            "risk=0.3 ratio"
        ]
        return response(json.dumps(RESULT).encode())

    transport(monkeypatch, handler)
    assert asyncio.run(webhook().extract(ROWS)) == list(ROWS)


def blocked(monkeypatch: pytest.MonkeyPatch, ip: str) -> None:
    transport(
        monkeypatch, lambda req: pytest.fail("Forbidden destination reached transport")
    )
    adapter = webhook()
    adapter.destination = "https://" + ip
    with pytest.raises(ValueError):
        asyncio.run(adapter.extract(ROWS))


def test_webhook_ssrf_reject_private_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    blocked(monkeypatch, "10.0.0.1")


def test_webhook_ssrf_reject_metadata_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    blocked(monkeypatch, "169.254.169.254")


def test_webhook_no_redirects_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []

    def redirect(req: httpx.Request) -> httpx.Response:
        seen.append(req.url)
        return httpx.Response(307, headers={"Location": "https://example.test/new"})

    transport(monkeypatch, redirect)
    with pytest.raises(ValueError):
        asyncio.run(webhook().extract(ROWS))
    assert len(seen) == 1


def test_webhook_response_size_cap_1mb(monkeypatch: pytest.MonkeyPatch) -> None:
    transport(monkeypatch, lambda req: response(b" " * (1024 * 1024 + 1)))
    with pytest.raises(ValueError, match="Invalid extractor response"):
        asyncio.run(webhook().extract(ROWS))


async def delayed(req: httpx.Request) -> httpx.Response:
    await asyncio.sleep(10)
    return response(b"")


def test_webhook_timeout_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = webhook()
    adapter.timeout_seconds = 1
    transport(monkeypatch, delayed)
    with pytest.raises(TimeoutError):
        asyncio.run(adapter.extract(ROWS))


def test_webhook_invalid_response_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    for body in (b"{}", json.dumps(RESULT).replace("0.3", "0.9").encode()):
        with monkeypatch.context() as patch:
            transport(patch, lambda req: response(body))
            with pytest.raises(ValueError):
                asyncio.run(webhook().extract(ROWS))


def test_webhook_health_check(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method == "HEAD" and not req.content
        return response(b"")

    transport(monkeypatch, handler)
    health = asyncio.run(webhook().health())
    assert health.ok and health.latency_ms >= 0

@pytest.fixture
def pilot(queued_pilot: Pilot) -> Pilot:
    return queued_pilot


def test_registered_webhook_uses_live_revision(pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    registration = registry.register()
    registry.provision()
    pilot.bundle.update(extractor="remote", registration_id=registration["registration_id"],
                        registration_revision=2, provider_region="us", provider_retention_days=0)
    calls = []
    def answer(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        assert req.url.host == "93.184.216.34"
        assert req.headers["host"] == req.extensions["sni_hostname"] == "extractor.example"
        return response(json.dumps(RESULT).encode())
    transport(monkeypatch, answer)
    source = {**pilot.body(), "extractor": "remote"}
    scan = pilot.scan(source)
    assert scan["items"][0]["actionable"]
    registry.provision(revision=2, token="fixture-rotated")
    url = pilot.d.base + "/expertise/scans/" + scan["scan_id"] + "/status"
    assert not pilot.d.client.get(url, headers=pilot.d.headers).json()["items"][0]["actionable"]
    assert pilot.send(source).status_code == 403 and len(calls) == 1
