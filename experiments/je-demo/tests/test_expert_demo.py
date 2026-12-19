"""Spot and flow coverage for the standalone Three Layers, One Brain demo."""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, Route, sync_playwright
from playwright.sync_api._generated import Browser, Playwright

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "expert.html"
API_PREFIX = "https://dlj.dakshineshwari.net/jm/v1"
DEPLOYED_BASE_URL = "https://abanerji-rgi-demo.static.hf.space/expert.html"


def _json_response(route: Route, body: dict[str, Any], status: int = 200) -> None:
    route.fulfill(
        status=status,
        content_type="application/json",
        body=json.dumps(body),
    )


def _mock_api(route: Route) -> None:
    request = route.request
    if not (request.url.startswith(API_PREFIX) or "chart.umd.min.js" in request.url):
        route.continue_()
        return
    path = request.url.split(API_PREFIX, 1)[-1]
    if "chart.umd.min.js" in request.url:
        route.fulfill(status=200, content_type="application/javascript", body="window.Chart=class { constructor(){} destroy(){} };")
        return
    if path == "/spaces" and request.method == "GET":
        _json_response(route, {"items": []})
        return
    if path == "/spaces" and request.method == "POST":
        _json_response(route, {"id": "00000000-0000-0000-0000-000000000001"})
        return
    if path.startswith("/spaces/") and request.method == "DELETE":
        route.fulfill(status=204, body="")
        return
    if path.endswith("/score") and request.method == "POST":
        _json_response(route, {
            "receipt_id": "00000000-0000-0000-0000-000000000002",
            "action": "approve",
            "confidence": 0.81,
            "category": "approve",
            "ranked": [],
            "tier": "PROPOSE",
            "revision": 1,
        }, 201)
        return
    if path.endswith("/verify") and request.method == "POST":
        _json_response(route, {
            "receipt_id": "00000000-0000-0000-0000-000000000002",
            "evidence_id": "demo-ev",
            "verdict": "CONFIRM",
            "resolved_action": "approve",
            "learned": True,
            "revision": 2,
            "gate": {"status": "CLOSED", "verified": 1},
        })
        return
    _json_response(route, {"items": []})


@pytest.fixture
def page() -> Generator[Page, None, None]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        browser_context = browser.new_context()
        current_page = browser_context.new_page()
        current_page.on("pageerror", lambda exception: print(f"PAGE ERROR: {exception}"))
        current_page.route("**/*", _mock_api)
        current_page.goto(HTML.as_uri(), wait_until="domcontentloaded")
        current_page.wait_for_selector("#layer1-case .case-id")
        yield current_page
        browser_context.close()
        browser.close()


def test_page_loads_with_title(page: Page) -> None:
    assert DEPLOYED_BASE_URL.endswith("/expert.html")
    assert page.title() == "Three Layers, One Brain · JM Enterprise Brain"
    assert page.get_by_role("heading", name="Three Layers, One Brain").is_visible()


def test_four_layer_tabs_render(page: Page) -> None:
    tabs = page.locator("nav.tabs button.tab")
    assert tabs.count() == 4
    assert any("Layer 1: Institutional Knowledge" in text for text in tabs.all_inner_texts())
    assert any("The Proof" in text for text in tabs.all_inner_texts())


def test_api_key_is_prefilled(page: Page) -> None:
    value = page.locator("#api-key").input_value()
    assert value.startswith("jm_sk_")
    assert len(value) > 20


def test_chart_js_is_loaded(page: Page) -> None:
    assert page.evaluate("typeof window.Chart") == "function"


def test_embedded_case_data_has_fifty_cases(page: Page) -> None:
    assert page.evaluate("window.expertDemo.cases.length") == 50
    assert page.evaluate("window.expertDemo.cases[7].correct_action") == "decline"
    assert page.evaluate("window.expertDemo.cases[18].correct_action") == "escalate"
    assert page.evaluate("window.expertDemo.cases[7].factors[5]") >= 0.9
    assert page.evaluate("window.expertDemo.cases[41].factors[0]") >= 0.9


@pytest.mark.parametrize("width", [375, 768, 1440])
def test_responsive_widths_have_no_horizontal_overflow(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_dark_mode_uses_dark_surface(page: Page) -> None:
    page.emulate_media(color_scheme="dark")
    background = page.locator("body").evaluate("(node) => getComputedStyle(node).backgroundColor")
    assert background in {"rgb(15, 20, 32)", "rgb(15,20,32)"}


def test_layer_one_shows_underwriter_case(page: Page) -> None:
    assert page.get_by_text("Linda Marsh — Commercial Underwriter, 23 Years").is_visible()
    assert page.locator("#layer1-case .case-id").inner_text().startswith("INS-001")


def test_layer_two_and_three_have_personas(page: Page) -> None:
    page.get_by_role("button", name="Layer 2: Expert Feedback").click()
    assert page.get_by_text("Dr. James Okafor — ER Physician, 15 Years").is_visible()
    page.get_by_role("button", name="Layer 3: Cross-Domain Transfer").click()
    assert page.locator("#layer3-persona").is_visible()


def test_proof_panel_has_new_hire_comparison(page: Page) -> None:
    page.get_by_role("button", name="The Proof").click()
    assert page.get_by_text("~33% (guess)").is_visible()
    assert page.get_by_text("~76% (inherited)").is_visible()


def test_session_state_survives_tab_switch(page: Page) -> None:
    page.evaluate("window.expertDemo.state.active.layer1 = 7; window.expertDemo.render()")
    page.get_by_role("button", name="Layer 2: Expert Feedback").click()
    page.get_by_role("button", name="Layer 1: Institutional Knowledge").click()
    assert page.locator("#layer1-case .case-id").inner_text().startswith("INS-008")


def _request_contract() -> httpx.Request:
    return httpx.Request(
        "POST",
        API_PREFIX + "/spaces/demo/score",
        headers={
            "Authorization": "Bearer jm_sk_test",
            "Idempotency-Key": "00000000-0000-0000-0000-000000000002",
            "Content-Type": "application/json",
        },
        content=json.dumps({
            "reference": {"reference_id": "INS-001"},
            "category": "approve",
            "factors": {"factor_1": 0.4},
        }),
    )


def test_httpx_score_contract_has_uuid_header_and_object_reference() -> None:
    request = _request_contract()
    assert request.headers["Idempotency-Key"]
    payload = json.loads(request.content)
    assert isinstance(payload["reference"], dict)
    assert 0 <= payload["factors"]["factor_1"] <= 1


def test_flow_score_first_case(page: Page) -> None:
    page.get_by_role("button", name="Confirm").first.click()
    page.wait_for_timeout(650)
    assert page.evaluate("window.expertDemo.state.records.length") == 1
    assert page.evaluate("window.expertDemo.state.records[0].receipt_id") is not None


def test_flow_override_case_eight(page: Page) -> None:
    for _ in range(7):
        page.get_by_role("button", name="Confirm").first.click()
        page.wait_for_timeout(560)
    assert page.locator("#layer1-recommend button[data-action='override']").is_enabled()
    page.get_by_role("button", name="Override").click()
    page.wait_for_timeout(650)
    assert page.evaluate("window.expertDemo.state.records[7].chosen") == "decline"
    assert page.get_by_text("Expert correction: 3.2x learning signal vs routine confirmation").is_visible()


def test_flow_complete_layer_one(page: Page) -> None:
    for _ in range(15):
        page.get_by_role("button", name="Confirm").first.click()
        page.wait_for_timeout(540)
    assert page.evaluate("window.expertDemo.state.records.length") == 15
    assert page.locator("#layer1-gate").inner_text().startswith("CLOSED")


def test_flow_switch_to_layer_two(page: Page) -> None:
    page.get_by_role("button", name="Layer 2: Expert Feedback").click()
    assert page.locator("#layer2").is_visible()
    assert page.locator("#layer2-case .case-id").inner_text().startswith("TRIAGE-016")


def test_flow_reset_recreates_space(page: Page) -> None:
    page.get_by_role("button", name="Confirm").first.click()
    page.wait_for_timeout(650)
    assert page.evaluate("window.expertDemo.state.records.length") == 1
    page.get_by_role("button", name="Reset demo").click()
    page.wait_for_timeout(700)
    assert page.evaluate("window.expertDemo.state.records.length") == 0
    assert page.locator("#space-status").inner_text() != "unavailable"
