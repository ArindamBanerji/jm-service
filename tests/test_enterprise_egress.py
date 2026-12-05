import asyncio
import os
from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException, Response
from playwright.async_api import Route, async_playwright

import billing
import email_service
import jm_service
import scheduler
import webhook_security
from dakshineshwari_common.egress import no_egress


def test_disconnected_integrations_never_open_transport(monkeypatch):
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "true")
    monkeypatch.setenv("PADDLE_API_KEY", "configured")
    monkeypatch.setenv("RESEND_API_KEY", "configured")

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected transport or queue claim")

    monkeypatch.setattr(httpx, "AsyncClient", unexpected)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    monkeypatch.setattr(scheduler, "_claim_webhook_deliveries", unexpected)
    assert billing.checkout_config(Response()) == {"enabled": False}
    with pytest.raises(HTTPException) as checkout:
        asyncio.run(billing.get_checkout_url("tenant", Mock()))
    assert checkout.value.status_code == 503
    assert not asyncio.run(email_service.send_email("recipient@example.test", "subject", "body"))
    assert asyncio.run(scheduler.send_trial_expiry_emails()) == 0
    assert asyncio.run(scheduler.dispatch_webhooks_once()) == 0
    with pytest.raises(HTTPException) as registration:
        asyncio.run(webhook_security.validate_public_https("https://callback.example/hook"))
    assert registration.value.status_code == 503
    assert not asyncio.run(scheduler._send_webhook("https://callback.example/hook", b"", "{}", 1)).delivered


def test_disconnected_production_requires_local_configuration(monkeypatch):
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "true")
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://db.example/dlj")
    monkeypatch.setenv("ADMIN_API_KEY", "configured")
    monkeypatch.setattr(jm_service, "labeling_engine", SimpleNamespace(dialect=SimpleNamespace(name="postgresql")))
    for name in ("RESEND_API_KEY", "PADDLE_API_KEY", "PADDLE_PRICE_MAP",
                 "PADDLE_WEBHOOK_SECRET", "WEBHOOK_ENCRYPTION_KEY"):
        monkeypatch.delenv(name, raising=False)
    jm_service.validate_production_config()
    monkeypatch.delenv("ADMIN_API_KEY")
    with pytest.raises(RuntimeError, match="ADMIN_API_KEY"):
        jm_service.validate_production_config()
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "typo")
    with pytest.raises(ValueError, match="ENTERPRISE_NO_EGRESS"):
        no_egress()


def test_disconnected_process_disables_sentry_and_restricts_browser(tmp_path):
    script = """
from unittest.mock import patch
from fastapi.testclient import TestClient
with patch("sentry_sdk.init", side_effect=AssertionError("unexpected Sentry startup")):
    import jm_service
response = TestClient(jm_service.app).get("/v1/billing/checkout-config")
assert response.status_code == 200 and response.json() == {"enabled": False}
assert response.headers["cache-control"] == "no-store"
assert "default-src 'self'" in response.headers["content-security-policy"]
assert "script-src 'self';" in response.headers["content-security-policy"]
assert response.headers["x-dns-prefetch-control"] == "off"
"""
    subprocess.run([sys.executable, "-c", script], check=True, timeout=90, env={
        **os.environ, "ENTERPRISE_NO_EGRESS": "1", "SENTRY_DSN": "https://a@sentry.example/1",
        "JM_DB_PATH": str(tmp_path / "legacy.db"), "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
    })


@pytest.mark.parametrize("status, enabled, expected", [(200, False, 0), (503, True, 0), (200, True, 1)])
def test_checkout_return_browser_requires_explicit_permission(status, enabled, expected):
    html = (Path(__file__).resolve().parents[1] / "frontend" / "index.html").read_text(encoding="utf-8")
    origin = "https://dlj.example"
    async def check_browser(playwright):
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        external: list[str] = []
        async def route(request: Route) -> None:
            url = request.request.url
            if url == origin + "/?_ptxn=txn_test":
                await request.fulfill(content_type="text/html", body=html)
            elif url == origin + "/v1/billing/checkout-config":
                await request.fulfill(status=status, json={"enabled": enabled})
            elif url.startswith(origin + "/"):
                await request.fulfill(content_type="application/javascript", body="")
            else:
                external.append(url)
                await request.fulfill(content_type="application/javascript", body="window.Paddle={Initialize(){}}")
        await page.route("**/*", route)
        await page.goto(origin + "/?_ptxn=txn_test", wait_until="networkidle")
        assert external == ["https://cdn.paddle.com/paddle/v2/paddle.js"] * expected
        await browser.close()

    async def run():
        async with async_playwright() as playwright:
            await check_browser(playwright)
    with asyncio.Runner(loop_factory=asyncio.ProactorEventLoop if sys.platform == "win32"
                        else asyncio.new_event_loop) as runner:
        runner.run(run())
