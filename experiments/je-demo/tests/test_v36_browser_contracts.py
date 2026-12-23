"""Deployment-specific demo connections and credential presentation."""

import re
from pathlib import Path

from playwright.sync_api import expect

from demo_host import serve
from tests.test_chains_pw import browser  # noqa: F401


def test_static_demo_assets_do_not_embed_service_credentials():
    demo = Path(__file__).resolve().parents[1]
    credential = re.compile(r"(?:jm_sk_|rlwy_proj_)[A-Za-z0-9_-]{25,}")
    for suffix in ("html", "js"):
        for asset in demo.glob(f"*.{suffix}"):
            assert credential.search(asset.read_text(encoding="utf8")) is None, asset.name


def test_connect_with_configured_api_and_masked_credential(browser):
    html = (Path(__file__).resolve().parents[1] / "brain_demo.html").read_text(
        encoding="utf8"
    )
    with serve() as (origin, key):
        page = browser.new_page(viewport={"width": 375, "height": 820})
        try:
            configured = html.replace(
                "<head>", f'<head><meta name="jm-api-base" content="{origin}/jm/v1">', 1
            )
            page.route(
                origin + "/static/brain_demo.html",
                lambda r: r.fulfill(body=configured, content_type="text/html"),
            )
            page.route("https://**/*", lambda r: r.abort())
            page.goto(origin + "/static/brain_demo.html")
            field = page.locator("#api-key")
            expect(field).to_have_attribute("type", "password")
            field.fill(key)
            page.get_by_role("button", name="Connect", exact=True).click()
            expect(page.locator("#status-text")).to_have_text("Connected")
        finally:
            page.close()
