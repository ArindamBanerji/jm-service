"""Offline browser tests for the enterprise demo.

The fixture caches the pinned Chart.js build on first use. For an air-gapped
first run, set JM_TEST_CHART_JS to a copy of the cdnjs file. Every JM request
from the UI goes through an isolated, stateful httpx.MockTransport.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from playwright.sync_api import Browser, Locator, Page, Route, expect, sync_playwright

HTML = Path(__file__).resolve().parents[1] / "expert.html"
BASE = "https://dlj.dakshineshwari.net/jm/v1"
CDN = "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"
DIGEST = "81ffafe13c37e1b25793b020d446f4d9739b949dadb7f9f79d709a0cad781c2f"
NAME = "enterprise-brain-demo"
DOMAINS = ("insurance", "clinical", "procurement")
GROUPS = (
    ["approve", "approve_with_conditions", "decline"],
    ["escalate", "monitor", "discharge"],
    ["auto_approve", "manual_review", "escalate_to_finance"],
)
FACTORS = [f"factor_{i}" for i in range(1, 7)]
ACTIONS = [action for group in GROUPS for action in group]
TABS = ["Layer 1: Knowledge", "Layer 2: Feedback", "Layer 3: Transfer", "The Proof"]


@pytest.fixture(scope="session")
def chart_bundle() -> bytes:
    cache = Path(os.environ.get("JM_TEST_CHART_JS", Path(tempfile.gettempdir()) / "jm-chart-4.4.1.umd.min.js"))
    if cache.exists():
        data = cache.read_bytes()
    else:
        response = httpx.get(CDN, timeout=30)
        response.raise_for_status()
        data = response.content
        assert hashlib.sha256(data).hexdigest() == DIGEST
        cache.write_bytes(data)
    assert hashlib.sha256(data).hexdigest() == DIGEST
    return data


@dataclass
class MockJM:
    space: str | None = None
    events: list[tuple[str, str]] = field(default_factory=list)
    receipts: dict[str, dict[str, Any]] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)
    evidence: dict[str, dict[str, Any]] = field(default_factory=dict)
    fail_next: dict[str, list[int]] = field(default_factory=dict)
    lost_verify: bool = False
    force_closed: bool = False
    hosted_schema: bool = False
    reject_timestamp: bool = False

    def gate(self) -> list[dict[str, Any]]:
        graduated = len(self.evidence) == 53 and not self.force_closed
        return [{"category": action, "status": "OPEN" if graduated and action == "escalate_to_finance" else "CLOSED"}
                for action in ACTIONS]

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/jm/v1")
        method = request.method
        self.events.append((method, path))
        assert request.headers["authorization"].startswith("Bearer jm_sk_")
        body = json.loads(request.content) if request.content else {}
        queue = self.fail_next.get(path.rsplit("/", 1)[-1])
        if queue:
            status = queue.pop(0)
            if status == 0:
                raise httpx.ConnectError("offline", request=request)
            return httpx.Response(status)
        if path == "/spaces":
            if method == "GET":
                items = [{"id": self.space, "config": {"name": NAME}}] if self.space else []
                return httpx.Response(200, json={"items": items, "next_cursor": None})
            assert method == "POST" and self.space is None
            if self.hosted_schema and "domain" in body:
                return httpx.Response(422, json={"detail": "Invalid request fields"})
            contract = {"oracle_policy": "reported"} if self.hosted_schema else {"domain": "enterprise"}
            assert body == {"name": NAME, **contract, "actions": ACTIONS, "categories": ACTIONS, "factors": FACTORS}
            self.space = str(uuid4())
            return httpx.Response(201, json={"id": self.space})
        prefix = f"/spaces/{self.space}"
        assert self.space and path.startswith(prefix)
        if path == prefix and method == "DELETE":
            self.space = None
            self.receipts.clear()
            self.keys.clear()
            self.evidence.clear()
            return httpx.Response(204)
        if path == prefix + "/gate" and method == "GET":
            return httpx.Response(200, json={"categories": self.gate()})
        assert method == "POST"
        if path == prefix + "/score":
            return self.score(request, body)
        assert path == prefix + "/verify"
        return self.verify(body)

    def score(self, request: httpx.Request, body: dict[str, Any]) -> httpx.Response:
        key = request.headers["idempotency-key"]
        assert str(UUID(key)) == key
        assert set(body) == {"reference", "category", "factors"}
        assert set(body["reference"]) == {"reference_id"}
        case_id = body["reference"]["reference_id"]
        assert isinstance(case_id, str)
        factors = body["factors"]
        assert list(factors) == FACTORS
        assert all(type(value) in (int, float) and 0 <= value <= 1 for value in factors.values())
        if key in self.keys:
            old = self.receipts[self.keys[key]]
            assert old["body"] == body
            return httpx.Response(201, json=old["score"])
        actions = next(group for group in GROUPS if body["category"] in group)
        # Fixed witness cases keep the response independent of the expert label.
        action = {"INS-008": "approve", "TRIAGE-019": "monitor", "PROC-042": "manual_review"}.get(
            case_id, actions[0]
        )
        inherited = any(
            self.receipts[event["receipt_id"]]["body"]["reference"]["reference_id"] == "TRIAGE-019"
            and event["executed_action"] == "escalate" for event in self.evidence.values()
        )
        if case_id == "TRIAGE-028":
            action = "escalate" if inherited else "monitor"
        ranked = [action, *(candidate for candidate in actions if candidate != action)]
        confidence = 0.40 if case_id == "PROC-036" else 0.81
        probabilities = [confidence, (1 - confidence) / 2, (1 - confidence) / 2]
        receipt = str(uuid4())
        score = {"receipt_id": receipt, "action": action, "category": body["category"],
                 "confidence": confidence, "ranked": [
                     {"action": name, "probability": p} for name, p in zip(ranked, probabilities)
                 ]}
        self.keys[key] = receipt
        self.receipts[receipt] = {"score": score, "body": body, "at": datetime.now(timezone.utc)}
        return httpx.Response(201, json=score)

    def verify(self, body: dict[str, Any]) -> httpx.Response:
        assert set(body) == {"receipt_id", "evidence_id", "observed_at", "executed_action"}
        receipt = self.receipts[body["receipt_id"]]
        if self.reject_timestamp:
            self.reject_timestamp = False
            return httpx.Response(422, json={"detail": "Observation time is invalid"})
        observed = datetime.fromisoformat(body["observed_at"].replace("Z", "+00:00"))
        assert observed > receipt["at"]
        assert body["executed_action"] in ACTIONS
        evidence_id = body["evidence_id"]
        assert evidence_id and self.evidence.setdefault(evidence_id, body) == body
        if self.lost_verify:
            self.lost_verify = False
            raise httpx.ReadError("response lost after commit")
        verdict = "CONFIRM" if receipt["score"]["action"] == body["executed_action"] else "OVERRIDE"
        return httpx.Response(200, json={"receipt_id": body["receipt_id"], "evidence_id": evidence_id,
                                          "verdict": verdict, "resolved_action": body["executed_action"]})


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def jm() -> MockJM:
    return MockJM()


@pytest.fixture
def page(browser: Browser, jm: MockJM, chart_bundle: bytes) -> Iterator[Page]:
    with browser.new_context() as context, httpx.Client(transport=httpx.MockTransport(jm.handle)) as client:
        tab = context.new_page()
        errors: list[str] = []
        tab.on("pageerror", lambda error: errors.append(str(error)))

        def intercept(route: Route) -> None:
            request = route.request
            if request.url == CDN:
                route.fulfill(body=chart_bundle, content_type="application/javascript")
            elif request.url.startswith(BASE + "/"):
                try:
                    response = client.request(request.method, request.url, headers=request.headers,
                                              content=request.post_data_buffer)
                except httpx.TransportError:
                    route.abort("failed")
                else:
                    route.fulfill(status=response.status_code, body=response.content,
                                  content_type="application/json")
            elif request.url == HTML.as_uri():
                route.continue_()
            else:
                errors.append("Unexpected request: " + request.url)
                route.abort()
        tab.route("**/*", intercept)
        tab.goto(HTML.as_uri())
        enter_key(tab)
        expect(tab.get_by_role("button", name="Score", exact=True)).to_be_enabled()
        yield tab
        assert not errors, errors


def enter_key(page: Page) -> None:
    field = page.get_by_label("Demo API key")
    expect(field).to_have_value("")
    field.fill("jm_sk_local-browser-fixture")
    page.get_by_role("button", name="Connect", exact=True).click()
    expect(page.locator("#connect-form")).to_be_hidden()


def panel(page: Page) -> Locator:
    return page.get_by_role("tabpanel")


def switch(page: Page, index: int) -> None:
    page.get_by_role("tab", name=TABS[index], exact=True).click()


def jump(page: Page, number: int) -> None:
    switch(page, 0 if number <= 15 else 1 if number <= 35 else 2)
    panel(page).get_by_role("combobox").select_option(label=str(number))


def score(page: Page) -> None:
    panel(page).get_by_role("button", name="Score", exact=True).click()
    expect(panel(page).locator("[data-op=confirm]")).to_be_visible()
    expect(panel(page).locator("[data-op=confirm]")).to_be_enabled()


def verify(page: Page, *, expert: bool = True) -> None:
    view = panel(page)
    override = view.locator("[data-op=override]")
    (override if expert and override.is_visible() else view.locator("[data-op=confirm]")).click()
    expect(view.locator("[data-op=next]")).to_be_visible()
    expect(view.locator("[data-op=next]")).to_be_enabled()


def complete(page: Page, start: int, end: int) -> None:
    jump(page, start)
    for number in range(start, end + 1):
        score(page)
        verify(page)
        if number < end:
            panel(page).locator("[data-op=next]").click()


def test_page_loads_with_title(page: Page) -> None:
    assert page.title() == "Three Layers, One Brain — JM Enterprise Brain Demo"
    expect(page.get_by_role("heading", level=1)).to_have_text("Three Layers, One Brain")


def test_four_tabs_and_headings(page: Page) -> None:
    assert page.get_by_role("tab").all_text_contents() == TABS
    for i, name in enumerate(["Layer 1: Institutional Knowledge", "Layer 2: Expert Feedback",
                              "Layer 3: Cross-Domain Transfer", "The Proof"]):
        switch(page, i)
        expect(panel(page).get_by_role("heading", name=name, exact=True)).to_be_visible()


def test_chart_js_loaded(page: Page) -> None:
    assert page.locator("script[src]").count() == 1
    assert page.locator("script[src]").get_attribute("src") == CDN
    assert page.evaluate("Chart.version") == "4.4.1"


def test_case_library(page: Page) -> None:
    cases = page.evaluate("window.expertDemo.cases")
    assert len(cases) == 50
    exceptions = dict.fromkeys(DOMAINS, 0)
    for index, case in enumerate(cases, start=1):
        group = 0 if index <= 15 else 1 if index <= 35 else 2
        assert case["id"] == f"{('INS', 'TRIAGE', 'PROC')[group]}-{index:03}"
        assert case["domain"] == DOMAINS[group]
        assert case["actions"] == GROUPS[group]
        assert case["correct_action"] == case["category"] and case["category"] in case["actions"]
        assert list(case["factors"]) == FACTORS and len(case["factor_labels"]) == 6
        values = case["factors"].values()
        assert all(0 <= value <= 1 for value in values)
        assert bool(case["override_note"]) == (index in {8, 19, 28, 42, 50})
        ordered = GROUPS[group] if group != 1 else GROUPS[group][::-1]
        uniform = ordered[min(2, int(sum(values) / 6 * 3))]
        exceptions[case["domain"]] += int(uniform != case["correct_action"])
    assert min(exceptions.values()) >= 3
    assert cases[7]["correct_action"] == "decline" and cases[7]["factors"]["factor_6"] >= .9
    assert cases[18]["correct_action"] == "escalate" and cases[18]["factors"] == cases[27]["factors"]
    assert cases[41]["factors"]["factor_1"] >= .9


def test_responsive_at_three_widths(page: Page) -> None:
    for width in [375, 768, 1440]:
        page.set_viewport_size({"width": width, "height": 900})
        for i in range(4):
            switch(page, i)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert panel(page).evaluate("(el) => el.getBoundingClientRect().left >= 16")
            for canvas in panel(page).locator("canvas").all():
                expect(canvas).to_be_visible()
                assert canvas.evaluate("el => el.getBoundingClientRect().right <= innerWidth")


def test_dark_mode(page: Page) -> None:
    page.emulate_media(color_scheme="dark")
    expect(page.locator("body")).to_have_css("background-color", "rgb(15, 20, 32)")
    page.emulate_media(color_scheme="light")
    expect(page.locator("body")).to_have_css("background-color", "rgb(246, 247, 251)")


def test_credential_cleared_after_connect(page: Page) -> None:
    expect(page.locator("#api-key")).to_have_value("")
    assert "jm_sk_local-browser-fixture" not in page.content()
    assert "jm_sk_local-browser-fixture" not in page.evaluate("JSON.stringify(sessionStorage)")


def test_radar_has_six_labeled_factors(page: Page) -> None:
    canvas = panel(page).locator("[data-slot=radar]")
    expect(canvas).to_be_visible()
    assert canvas.evaluate("c => Chart.getChart(c).data.labels") == [
        "Occupancy", "Construction", "Claims History", "Location Risk", "Coverage Adequacy", "Loss Control"]
    assert canvas.evaluate("c => Chart.getChart(c).config.type") == "radar"


def test_running_accuracy_chart(page: Page) -> None:
    canvas = panel(page).locator("[data-slot=history]")
    expect(canvas).to_be_visible()
    assert canvas.evaluate("c => Chart.getChart(c).data.datasets[0].data") == []


def test_gate_starts_closed(page: Page) -> None:
    expect(panel(page).locator(".gate")).to_have_text("CLOSED (0/50 verified)")
    expect(panel(page).locator(".dot")).to_have_class("dot closed")


def test_tab_switch_and_reload_restore_case(page: Page) -> None:
    jump(page, 8)
    score(page)
    switch(page, 1)
    expect(panel(page).locator(".persona")).to_have_text("Dr. James Okafor — ER Physician, 15 Years")
    page.reload()
    assert page.evaluate("expertDemo.state.scores.length") == 0
    enter_key(page)
    expect(page.get_by_role("tab", name=TABS[1])).to_have_attribute("aria-selected", "true")
    switch(page, 0)
    expect(panel(page).locator(".case-id")).to_have_text("INS-008")
    expect(panel(page).locator("[data-op=override]")).to_be_enabled()


def test_proof_table_and_reset(page: Page, jm: MockJM) -> None:
    complete(page, 1, 1)
    original = jm.space
    switch(page, 3)
    jm.hosted_schema = True
    assert panel(page).locator("tbody td").all_text_contents() == ["33%", "Inherited", "Inherited"]
    assert panel(page).locator(".diagram li").count() == 3
    page.get_by_role("button", name="Reset demo").click()
    expect(panel(page).locator(".gate")).to_have_text("CLOSED (0/50 verified)")
    assert ("DELETE", f"/spaces/{original}") in jm.events
    assert jm.events.count(("POST", "/spaces")) == 3
    assert jm.space != original and len(jm.receipts) == 20 and len(jm.evidence) == 3
    assert page.evaluate("expertDemo.state.scores.length + expertDemo.state.verifications.length") == 0


def test_named_space_reused(page: Page, jm: MockJM) -> None:
    original = jm.space
    page.reload()
    enter_key(page)
    expect(panel(page).get_by_role("button", name="Score", exact=True)).to_be_enabled()
    assert page.evaluate("config.name") == NAME and jm.space == original
    assert jm.events.count(("POST", "/spaces")) == 1


def test_errors_and_retry_controls(page: Page, jm: MockJM) -> None:
    jm.fail_next["score"] = [429, 429, 500, 0]
    panel(page).get_by_role("button", name="Score", exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text("Rate limited")
    assert jm.events.count(("POST", f"/spaces/{jm.space}/score")) == 22
    retry = page.get_by_role("button", name="Retry", exact=True)
    retry.click()
    expect(page.get_by_role("alert")).to_contain_text("API error")
    retry.click()
    expect(page.get_by_role("alert")).to_contain_text("Cannot reach JM API")
    expect(page.get_by_role("alert")).not_to_contain_text("jm_sk_local-browser-fixture")
    retry.click()
    expect(panel(page).locator("[data-op=confirm]")).to_be_enabled()
    expect(page.get_by_role("alert")).to_be_hidden()


def test_case_card_has_narrative_and_persona(page: Page) -> None:
    expect(panel(page).locator(".case-id")).to_have_text("INS-001")
    expect(panel(page).locator(".narrative")).to_contain_text("owner-operated print shop")
    expect(panel(page).locator(".persona")).to_have_text("Linda Marsh — Commercial Underwriter, 23 Years")
    switch(page, 2)
    expect(panel(page).locator(".persona")).to_have_text("Kenji Tanaka — Procurement Director")


def test_f1_score_first_insurance_case_and_verify(page: Page, jm: MockJM) -> None:
    score(page)
    expect(panel(page).locator("[data-slot=action]")).to_have_text("approve")
    expect(panel(page).locator("[data-slot=confidence]")).to_have_text("81% confidence")
    assert panel(page).locator(".ranking li").count() == 3
    expect(panel(page).locator("[data-op=override]")).to_be_hidden()
    assert len(jm.receipts) == 21 and len(jm.evidence) == 3
    jm.reject_timestamp = True
    verify(page)
    assert jm.events.count(("POST", f"/spaces/{jm.space}/verify")) == 5
    assert next(reversed(jm.evidence.values()))["receipt_id"] == next(reversed(jm.receipts))
    expect(panel(page).locator("[data-slot=accuracy]")).to_have_text("100%")


def test_f2_override_case_8_and_recover_lost_response(page: Page, jm: MockJM) -> None:
    jump(page, 8)
    score(page)
    jm.lost_verify = True
    panel(page).locator("[data-op=override]").click()
    expect(page.get_by_role("alert")).to_contain_text("Cannot reach JM API")
    page.reload()
    enter_key(page)
    expect(panel(page).locator("[data-op=confirm]")).to_be_disabled()
    verify(page)
    expect(panel(page).locator(".note")).to_contain_text("Expert correction: 3.2x learning signal")
    assert next(reversed(jm.evidence.values()))["executed_action"] == "decline"
    assert len(jm.evidence) == 4 and len(jm.receipts) == 21


def test_f3_complete_all_insurance_cases(page: Page) -> None:
    complete(page, 1, 15)
    expect(panel(page).locator("[data-slot=completed]")).to_have_text("15 / 15")
    expect(panel(page).locator(".gate")).to_have_text("CLOSED (15/50 verified)")
    assert panel(page).locator("[data-slot=history]").evaluate("c => Chart.getChart(c).data.labels.length") == 15


def test_f4_inherited_expertise_changes_at_handoff(page: Page) -> None:
    complete(page, 1, 1)
    jump(page, 16)
    expect(panel(page).locator(".case-id")).to_have_text("TRIAGE-016")
    expect(panel(page).locator(".context")).to_have_text("Inherited expertise: 1 prior decisions")
    score(page)
    verify(page)
    jump(page, 26)
    expect(panel(page).locator(".persona")).to_have_text("Dr. Priya Nair — Junior Physician, 3 Years")
    expect(panel(page).locator(".context")).to_have_text("Inherited expertise: 2 prior decisions")


def test_f5_verify_okafor_override(page: Page, jm: MockJM) -> None:
    complete(page, 19, 19)
    expect(panel(page).locator(".note")).to_contain_text("The history pattern is the signal")
    assert next(reversed(jm.evidence.values()))["executed_action"] == "escalate"


def test_f6_nair_sees_transferred_recommendation(page: Page) -> None:
    complete(page, 19, 19)
    jump(page, 28)
    score(page)
    expect(panel(page).locator("[data-slot=action]")).to_have_text("escalate")
    expect(panel(page).locator(".note")).to_have_text(page.evaluate("expertDemo.cases[27].override_note"))
    expect(panel(page).locator("[data-op=override]")).to_be_hidden()


def test_f7_procurement_gate_uses_live_category_status(page: Page, jm: MockJM) -> None:
    complete(page, 1, 35)
    jump(page, 36)
    score(page)
    expect(panel(page).locator(".context")).to_be_hidden()
    verify(page)
    complete(page, 37, 42)
    expect(panel(page).locator(".context")).to_have_text("Transfer indicator: pattern from clinical triage")
    expect(panel(page).locator(".note")).to_contain_text("Pattern origin: clinical triage.")
    complete(page, 43, 49)
    expect(panel(page).locator(".gate")).to_have_text("CLOSED (49/50 verified)")
    complete(page, 50, 50)
    expect(panel(page).locator(".gate")).to_have_text("OPEN (50/50 verified)")
    expect(panel(page).locator(".dot.open")).to_be_visible()
    expect(panel(page).locator(".celebrate")).to_have_text(page.evaluate("expertDemo.cases[49].override_note"))
    assert len(jm.evidence) == 53
    jump(page, 49)
    expect(panel(page).locator(".gate")).to_have_text("CLOSED (50/50 verified)")


def test_f8_compound_curve_contains_every_verified_decision(page: Page, jm: MockJM) -> None:
    # Confirm a disagreement first to give the curve a known, non-flat series.
    jump(page, 8)
    score(page)
    verify(page, expert=False)
    complete(page, 1, 7)
    jm.force_closed = True
    complete(page, 9, 50)
    expect(panel(page).locator(".gate")).to_have_text("CLOSED (50/50 verified)")
    expect(panel(page).locator(".celebrate")).to_have_count(0)
    panel(page).get_by_role("button", name="View The Proof").click()
    canvas = page.locator("#proof-chart")
    data = canvas.evaluate("c => Chart.getChart(c).data")
    assert len(data["labels"]) == len(set(data["labels"])) == 50
    assert data["labels"][:2] == ["INS-008", "INS-001"]
    curve = data["datasets"][0]
    assert curve["data"] == pytest.approx([100 * i / (i + 1) for i in range(50)])
    assert curve["pointBackgroundColor"] == ["#DC2626"] * 15 + ["#2563EB"] * 20 + ["#16A34A"] * 15
    expect(page.locator("#proof-count")).to_have_text("50 of 50 verified")
