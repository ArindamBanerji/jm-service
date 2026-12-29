"""Browser contracts using captured P0b responses from the live empty and reference ledgers."""
from __future__ import annotations

from collections.abc import Iterator
import gzip
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Browser, Page, Route, expect, sync_playwright
import pytest

from experiments.cdk.serve_parts_demo import PartsHandler

with gzip.open(Path(__file__).with_name("fixtures") / "parts_preview_v1.json.gz", "rt", encoding="utf8") as stream:
    CAPTURE = json.load(stream)


@pytest.fixture(scope="module")
def demo_url() -> Iterator[str]:
    with ThreadingHTTPServer(("127.0.0.1", 0), PartsHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/parts_demo.html"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope="module")
def chromium() -> Iterator[Browser]:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-proxy-server"])
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def page(chromium: Browser, demo_url: str) -> Iterator[Page]:
    context = chromium.new_context(viewport={"width": 1440, "height": 900}, color_scheme="light")
    tab = context.new_page()
    errors: list[str] = []
    tab.on("pageerror", lambda exc: errors.append(str(exc)))
    tab.add_init_script("window.PARTS_API = location.origin")
    def read(route: Route) -> None:
        assert route.request.method == "GET"
        path = urlsplit(route.request.url)
        name = path.path.split("/")[-1].removeprefix("supplier-")
        query = parse_qs(path.query)
        result: Any
        if "category" in query:
            result = CAPTURE["categories"][query["category"][0]]
        elif "landed_cost_improvement_pct" in query:
            assert float(query["landed_cost_improvement_pct"][0]) == .01
            result = CAPTURE["live"]["performance-1pct"]
        else:
            result = CAPTURE["seeded"].get(name, CAPTURE["live"].get(name))
        assert result is not None, route.request.url
        route.fulfill(json=result)
    tab.route("**/api/parts/**", read)
    try:
        tab.goto(demo_url, wait_until="domcontentloaded")
        expect(tab.get_by_role("tabpanel")).to_contain_text("Procurement overview")
        yield tab
        assert not errors
    finally:
        context.close()


def select(page: Page, name: str) -> None:
    page.get_by_role("tab", name=name, exact=True).click()


def test_six_tabs_accessible(page: Page) -> None:
    tabs = page.get_by_role("tab")
    expect(tabs).to_have_count(6)
    tabs.first.focus()
    for i in range(1, 6):
        page.keyboard.press("ArrowRight")
        expect(tabs.nth(i)).to_be_focused()
        expect(tabs.nth(i)).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Home")
    page.keyboard.press("ArrowLeft")
    expect(tabs.last).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.get_by_role("tabpanel")).to_be_focused()


def test_dashboard_metrics(page: Page) -> None:
    expect(page.get_by_text("1/6 gates open")).to_be_visible()
    expect(page.get_by_text("$47,000", exact=True)).to_be_visible()
    expect(page.locator(".tiles .card").last.locator(".big")).to_have_text("1")
    expect(page.locator("time")).to_have_attribute("datetime", CAPTURE["seeded"]["dashboard"]["snapshot_time"])
    flag = CAPTURE["seeded"]["dashboard"]["flagged_orders"][0]
    page.get_by_role("button", name=flag["order_id"], exact=False).click()
    expect(page.locator(".order")).to_have_count(1)
    expect(page.locator(".detail")).to_contain_text(flag["receipt_id"])
    page.get_by_role("button", name="Clear filter").click()
    expect(page.locator(".order")).to_have_count(30)
    path = "**/api/parts/preview/dashboard"
    page.route(path, lambda route: route.fulfill(status=503, body="unavailable"))
    select(page, "Dashboard")
    expect(page.get_by_role("alert")).to_contain_text("Service unavailable")
    page.route(path, lambda route: route.fulfill(json=CAPTURE["live"]["dashboard"]))
    page.get_by_role("button", name="Retry").click()
    expect(page.get_by_text("No decisions yet.", exact=True)).to_be_visible()
    expect(page.get_by_text("0/6 gates open")).to_be_visible()


def test_orders_table_sortable(page: Page) -> None:
    select(page, "Order Triage")
    rows = page.locator("tr.order")
    expect(rows).to_have_count(30)
    btn = page.get_by_role("button", name="Order ID")
    btn.click()
    expect(rows.first).to_contain_text("PO-001")
    btn.click()
    expect(rows.first).to_contain_text("PO-030")
    expect(page.get_by_text("✗ Override", exact=True)).to_have_count(1)
    expect(page.get_by_text("✓ Confirm", exact=True)).to_have_count(29)
    rows.first.click()
    expect(page.locator(".detail")).to_contain_text("Supplier quotes")
    expect(page.locator(".detail")).to_contain_text("Raw factors")


def test_supplier_entity_detail(page: Page) -> None:
    select(page, "Supplier Intel")
    cards = page.locator("[data-supplier]")
    expect(cards).to_have_count(12)
    cards.first.click()
    pane = page.get_by_role("tabpanel")
    expect(pane).to_contain_text("Entity offset")
    expect(pane).to_contain_text("Quality observations")
    expect(pane).to_contain_text(CAPTURE["seeded"]["national-pdc"]["quality_observations"][0]["receipt_id"])
    page.get_by_role("button", name="All suppliers").click()
    expect(cards).to_have_count(12)
    expect(cards.first).to_be_focused()


def test_inventory_reconciliation(page: Page) -> None:
    select(page, "Inventory")
    pane = page.get_by_role("tabpanel")
    for value in ("340 items", "$47,000", "23 cores", "$2,760", "$17,000", "$7,600", "$10,000"):
        expect(pane).to_contain_text(value)
    expect(pane.locator("tbody tr")).to_have_count(23)
    expect(pane.get_by_role("cell", name="80%", exact=True).first).to_be_visible()


def test_evidence_gates(page: Page) -> None:
    select(page, "Evidence")
    gates = page.locator(".gate")
    expect(gates).to_have_count(6)
    reference = CAPTURE["seeded"]["evidence"]["gates"]
    for i, g in enumerate(reference):
        expect(gates.nth(i)).to_contain_text(g["status"])
        expect(gates.nth(i)).to_contain_text(str(g["threshold"]))
    expect(page.locator(".gate.open")).to_contain_text("Brakes")
    expect(page.locator("#panel-evidence tbody tr")).to_have_count(20)


def test_performance_economics(page: Page) -> None:
    select(page, "Performance")
    pane = page.get_by_role("tabpanel")
    for value in ("$75,382", "$114,476", "$41,039", "0.00 pp", "30 paired"):
        expect(pane).to_contain_text(value)
    expect(pane.locator("svg polyline")).to_have_count(2)
    pane.get_by_text("Chart values").click()
    expect(pane.locator("tbody tr").last).to_contain_text("100%")
    page.route("**/preview/performance", lambda r: r.fulfill(json=CAPTURE["live"]["performance"]))
    select(page, "Performance")
    expect(pane).to_contain_text("Insufficient data for learning curve")


def test_dark_mode_and_mobile(page: Page) -> None:
    before = page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")
    page.get_by_role("button", name="Toggle dark mode").click()
    assert before != page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")
    page.set_viewport_size({"width": 375, "height": 812})
    for tab in page.get_by_role("tab").all():
        tab.click()
        panel = page.get_by_role("tabpanel")
        expect(panel.get_by_role("heading").first).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
