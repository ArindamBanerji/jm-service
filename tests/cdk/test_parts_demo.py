"""Browser contracts using captured P0b responses from the live empty and reference ledgers."""
from __future__ import annotations

from collections.abc import Iterator
import gzip
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
from uuid import uuid4
from threading import Thread
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Browser, Page, Route, expect, sync_playwright
import pytest

from experiments.cdk.serve_parts_demo import PartsHandler

with gzip.open(Path(__file__).with_name("fixtures") / "parts_preview_v1.json.gz", "rt", encoding="utf8") as stream:
    CAPTURE = json.load(stream)

# The live P0b ledger now has the two documented mismatches.  Keep the older
# captured fixture usable while exercising the current 28/30 result contract.
for _order in CAPTURE["seeded"]["orders"]["orders"]:
    if _order["order_id"] == "PO-018":
        _order.update(scored_action="alternate", truth="review", verdict="OVERRIDE")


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
        path = urlsplit(route.request.url)
        if route.request.method == "POST":
            if path.path.endswith("/score"):
                route.fulfill(json={"receipt_id": "demo-new-receipt", "action": "review", "confidence": .77,
                                    "ranked": [{"action": "review", "probability": .77},
                                               {"action": "order", "probability": .15},
                                               {"action": "alternate", "probability": .05},
                                               {"action": "hold", "probability": .03}],
                                    "tier": "SHADOW", "revision": 1, "entity_offset": 0.0, "entity_count": 0})
                return
            if path.path.endswith("/verify"):
                route.fulfill(json={"receipt_id": "demo-new-receipt", "evidence_id": "demo-evidence",
                                    "verdict": "CONFIRM", "gate": {"category": "brakes", "status": "CLOSED",
                                    "verified": 1, "alpha": 1.0, "q": 1.0, "signal": 1.0, "theta": 1.1765},
                                    "learned": False})
                return
        assert route.request.method == "GET"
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
    # Keep captured-response tests independent of loopback document transport.
    # The end-to-end test below uses the actual HTTP page and both POST routes.
    tab.route(demo_url, lambda route: route.fulfill(
        path=str(Path(__file__).resolve().parents[2] / "experiments/cdk/parts_demo.html"),
        content_type="text/html; charset=utf-8"))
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
    expect(page.get_by_text("✗ Override", exact=True)).to_have_count(2)
    expect(page.get_by_text("✓ Confirm", exact=True)).to_have_count(28)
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


def test_orders_table_rows(page: Page) -> None:
    select(page, "Order Triage")
    expect(page.locator("tr.order")).to_have_count(30)
    expect(page.locator('tr.order[data-order="PO-006"]')).to_have_class(re.compile("incorrect"))
    expect(page.locator('tr.order[data-order="PO-018"]')).to_have_class(re.compile("incorrect"))
    expect(page.get_by_text("✓ Confirm", exact=True)).to_have_count(28)
    expect(page.get_by_text("✗ Override", exact=True)).to_have_count(2)


def test_orders_sort(page: Page) -> None:
    select(page, "Order Triage")
    rows = page.locator("tr.order")
    initial = rows.evaluate_all("els => els.map(el => el.dataset.order)")
    category = page.get_by_role("button", name=re.compile(r"^Category"))
    category.click()
    ordered = rows.evaluate_all("els => els.map(el => el.dataset.order)")
    category.click()
    reversed_order = rows.evaluate_all("els => els.map(el => el.dataset.order)")
    assert ordered != initial and reversed_order != ordered and reversed_order[0] != ordered[0]
    page.get_by_role("button", name=re.compile(r"^Confidence")).click()
    confidence_order = rows.evaluate_all("els => els.map(el => el.dataset.order)")
    assert confidence_order[0] != confidence_order[-1]


def test_order_expand_detail(page: Page) -> None:
    select(page, "Order Triage")
    row = page.locator('tr.order[data-order="PO-001"]')
    row.click()
    detail = page.locator(".detail")
    expect(detail).to_contain_text("Supplier quotes")
    expect(detail).to_contain_text("National PDC")
    expect(detail).to_contain_text("Unit cost")
    expect(detail.locator(".factor-row")).to_have_count(5)
    expect(detail).to_contain_text("Receipt")
    row.click()
    expect(page.locator(".detail")).to_have_count(0)


def test_score_new_order(page: Page) -> None:
    select(page, "Order Triage")
    page.get_by_role("button", name="Score a sample order").click()
    expect(page.locator("form[data-score-form]")).to_be_visible()
    page.locator("form[data-score-form] button[type=submit]").click()
    expect(page.locator(".scorebox")).to_contain_text("Action")
    expect(page.locator("form[data-verify-form]")).to_be_visible()
    page.get_by_role("button", name="Verify decision").click()
    expect(page.locator(".scorebox")).to_contain_text("Verified receipt")
    expect(page.locator("tr.order")).to_have_count(31)


def test_supplier_cards(page: Page) -> None:
    select(page, "Supplier Intel")
    cards = page.locator("[data-supplier-card]")
    expect(cards).to_have_count(12)
    expect(cards.first).to_contain_text("OEM")
    expect(cards.first.locator(".bar")).to_have_count(2)
    expect(cards.first).to_contain_text("Entity offset")
    expect(cards.first).to_contain_text("orders scored")


def test_supplier_entity_drill(page: Page) -> None:
    select(page, "Supplier Intel")
    page.locator("[data-supplier-card] button[data-supplier]").first.click()
    pane = page.get_by_role("tabpanel")
    expect(pane).to_contain_text("Quality observations timeline")
    expect(pane).to_contain_text("Cross-store intelligence")
    expect(pane).to_contain_text("Historical fixture")
    page.get_by_role("button", name="All suppliers").click()
    expect(page.locator("[data-supplier-card]")).to_have_count(12)


def test_supplier_comparison(page: Page) -> None:
    select(page, "Supplier Intel")
    checks = page.locator("input[data-compare]")
    checks.nth(0).check()
    checks.nth(1).check()
    expect(page.locator(".compare-table")).to_contain_text("Supplier comparison")
    assert page.locator(".compare-table .winner").count() > 0


def test_retail_fleet_filter(page: Page) -> None:
    select(page, "Order Triage")
    counts = {kind: sum(o["customer_type"] == kind for o in CAPTURE["seeded"]["orders"]["orders"])
              for kind in ("retail", "fleet")}
    page.locator('[data-customer-filter="retail"]').click()
    expect(page.locator("tr.order")).to_have_count(counts["retail"])
    page.locator('[data-customer-filter="fleet"]').click()
    expect(page.locator("tr.order")).to_have_count(counts["fleet"])
    page.locator('[data-customer-filter="all"]').click()
    expect(page.locator("tr.order")).to_have_count(30)


def test_evidence_gate_detail(page: Page) -> None:
    select(page, "Evidence")
    expected = CAPTURE["seeded"]["evidence"]["gates"]
    gates = page.locator(".gate")
    expect(gates).to_have_count(6)
    for i, source in enumerate(expected):
        row = gates.nth(i)
        expect(row.locator(".pill")).to_have_text(source["status"])
        expect(row.locator(".gate-formula")).to_contain_text(str(source["threshold"]))
        fill = row.locator(".bar i").evaluate("e => parseFloat(e.style.width)")
        assert fill == pytest.approx(min(100, 100 * source["progress"]), abs=.001)


def test_evidence_decision_history(page: Page) -> None:
    # Include both outcomes even when a reference capture's last override
    # has aged out of the latest twenty receipts.
    evidence = CAPTURE["seeded"]["evidence"]
    history = [dict(r) for r in evidence["recent_decisions"]]
    history[0].update(truth="alternate", verdict="OVERRIDE", learned=True)
    page.route("**/preview/evidence", lambda r: r.fulfill(json=dict(evidence, recent_decisions=history)))
    select(page, "Evidence")
    rows = page.locator(".history-wrap tbody tr")
    expect(rows).to_have_count(20)
    assert [int(v) for v in rows.locator("td:first-child").all_text_contents()] == sorted(
        (r["decision_num"] for r in history), reverse=True)
    expect(rows.first).to_contain_text("✓ Applied")
    confirm = rows.filter(has=page.locator(".final-confirm")).first
    assert rows.first.evaluate("e => getComputedStyle(e).backgroundColor") != confirm.evaluate("e => getComputedStyle(e).backgroundColor")
    rows.first.locator("summary").click()
    expect(rows.first).to_contain_text(history[0]["receipt_id"])
    expect(rows.first).to_contain_text(history[0]["category"].capitalize())


def test_evidence_factor_contribution(page: Page) -> None:
    select(page, "Evidence")
    factors = CAPTURE["seeded"]["evidence"]["factor_contribution"]
    labels = page.locator(".factor-stat code")
    expect(labels).to_have_count(5)
    assert set(labels.all_text_contents()) == set(factors)
    for label, value in factors.items():
        bar = page.locator(".factor-stat").filter(has_text=label).locator(".bar i")
        assert bar.evaluate("e => parseFloat(e.style.width)") == pytest.approx(100 * value, abs=.001)


def test_inventory_aging_buckets(page: Page) -> None:
    select(page, "Inventory")
    aging = CAPTURE["live"]["inventory"]["aging"]
    buckets = page.locator(".age-bucket")
    expect(buckets).to_have_count(4)
    assert sum(b["items"] for b in aging["buckets"]) == 340
    assert sum(b["cost"] for b in aging["buckets"]) == pytest.approx(47000)
    for i, source in enumerate(aging["buckets"]):
        expect(buckets.nth(i)).to_contain_text(source["label"])
        expect(buckets.nth(i)).to_contain_text(f'{source["items"]} items')
        expect(buckets.nth(i)).to_contain_text("% of stock at cost")
    cards = page.locator(".disposition")
    expect(cards).to_have_count(4)
    expect(cards.first).to_contain_text("$20,000")
    expect(cards.first).to_contain_text("$17,000")


def test_inventory_cores(page: Page) -> None:
    select(page, "Inventory")
    status = page.locator(".core-status")
    for text in ("Outstanding 23", "$2,760 exposure", "Manifested 0", "Credited 0"):
        expect(status).to_contain_text(text)
    rows = page.locator(".core-list tbody tr")
    expect(rows).to_have_count(23)
    cores = CAPTURE["live"]["inventory"]["cores"]["items"]
    for i, core in enumerate(cores):
        fill = rows.nth(i).locator(".bar i").evaluate("e => parseFloat(e.style.width)")
        assert fill == pytest.approx(100*(core["credited"]+1)/(core["resolved"]+2), abs=.001)
    rows.first.locator("summary").click()
    expect(rows.first).to_contain_text(cores[0]["ro_number"])


def test_performance_jev(page: Page) -> None:
    select(page, "Performance")
    jev = CAPTURE["seeded"]["performance"]["jev"]
    tiles = page.get_by_role("tabpanel").locator(".tiles")
    expect(tiles).to_contain_text(f'{jev["delta_pp"]:.2f} pp')
    expect(tiles).to_contain_text(f'{jev["paired"]} paired decisions')
    for i, key in enumerate(("learned", "cold"), 1):
        tile = tiles.locator(".card").nth(i)
        expect(tile).to_contain_text(f'{100*jev[key+"_accuracy"]:.2f}%')
        expect(tile).to_contain_text(f'{jev[key+"_correct"]} correct')


def test_performance_economics_sensitivity(page: Page) -> None:
    select(page, "Performance")
    pane = page.get_by_role("tabpanel")
    expect(pane.locator("[data-scenario]:visible")).to_contain_text("$75,382")
    pane.locator('input[name="landed-cost"][value="1"]').check()
    scenario = pane.locator("[data-scenario]:visible")
    expect(scenario).to_contain_text("$41,039")
    expect(scenario).to_contain_text("$114,476")
    scenario.locator("summary").click()
    expect(scenario.locator("dd")).to_have_count(len(CAPTURE["live"]["performance"]["economics"]["assumptions"]))
    expect(scenario.locator("dd").filter(has_text="$186")).to_be_visible()


def test_performance_learning_curve(page: Page) -> None:
    select(page, "Performance")
    pane = page.get_by_role("tabpanel")
    chart = pane.get_by_role("img")
    expect(chart.locator("polyline")).to_have_count(2)
    for label in ["1", "30", "100%", "Decision number"]:
        expect(chart.get_by_text(label, exact=True)).to_have_count(1)
    snapshots = pane.locator(".checkpoint-list summary")
    expect(snapshots).to_have_count(3)
    snapshots.nth(1).click()
    expect(pane.locator(".checkpoint-list details[open]")).to_contain_text("OPEN · 20 verified")
    sparse = dict(CAPTURE["seeded"]["performance"])
    sparse["rolling_accuracy"] = sparse["rolling_accuracy"][:5]
    page.route("**/preview/performance", lambda r: r.fulfill(json=sparse))
    select(page, "Performance")
    expect(pane.get_by_role("heading", name="Cumulative accuracy · available verifications")).to_be_visible()
    expect(pane.get_by_role("img").locator("polyline")).to_have_count(2)


def test_e2e_score_verify_evidence(chromium: Browser, demo_url: str) -> None:
    """Issue one uniquely referenced demo receipt against the running S2P service."""
    context = chromium.new_context()
    tab = context.new_page()
    errors: list[str] = []
    tab.on("pageerror", lambda exc: errors.append(str(exc)))
    tab.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    origin = demo_url.rsplit("/", 1)[0]
    try:
        before = context.request.get(origin + "/api/parts/preview/performance").json()["jev"]
        tab.goto(demo_url)
        select(tab, "Order Triage")
        tab.get_by_role("button", name="Score a sample order").click()
        sample = CAPTURE["seeded"]["orders"]["orders"][-1]
        ref = "P3-PW-" + str(uuid4())
        form = tab.locator("[data-score-form]")
        form.locator('[name="sample"]').select_option(sample["order_id"])
        form.locator('[name="entity_id"]').fill(sample["supplier_id"])
        form.locator('[name="reference_id"]').fill(ref)
        with tab.expect_response("**/api/parts/score") as score:
            form.get_by_role("button", name="Issue score").click()
        assert score.value.ok, score.value.text()
        issued = score.value.json()
        expect(tab.locator("[data-verify-form]")).to_contain_text(issued["receipt_id"][-12:])
        tab.locator('[name="executed_action"]').select_option(sample["truth"])
        with tab.expect_response("**/api/parts/verify") as verify:
            tab.get_by_role("button", name="Verify decision").click()
        assert verify.value.ok and verify.value.json()["receipt_id"] == issued["receipt_id"]
        expect(tab.locator(".scorebox")).to_contain_text("Verified receipt")
        select(tab, "Evidence")
        receipt = tab.locator(".history-wrap details").filter(has_text=issued["receipt_id"])
        receipt.locator("summary").click()
        expect(receipt).to_contain_text(ref)
        select(tab, "Performance")
        expect(tab.get_by_role("tabpanel")).to_contain_text(f'{before["scored"]+1} scored')
        expect(tab.get_by_role("tabpanel")).to_contain_text(f'{before["paired"]+1} paired decisions')
        assert not errors
    finally:
        context.close()
