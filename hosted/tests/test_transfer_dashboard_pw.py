"""Browser interaction with the real JM API using Playwright's transport adapter."""
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect
import pytest

from tests.test_chains_pw import browser  # noqa: F401 - shared browser installation fixture
from tests.test_transfer_dashboard import desk  # noqa: F401 - real app, two compatible spaces


class Center:
    def __init__(self, page, desk):
        self.page, self.desk = page, desk

    def el(self, name):
        return self.page.locator("#tc-" + name)

    def show(self):
        self.page.get_by_role("button", name="Transfer Center", exact=True).click()
        expect(self.el("donor").locator("option")).to_have_count(2)
        self.el("donor").select_option(self.desk.donor)
        expect(self.el("from")).to_have_text("North desk")
        expect(self.el("to")).to_have_text("South desk")

    def qualify(self):
        self.desk.earn(50)
        self.el("refresh").click()
        expect(self.el("badge")).to_have_text("Ready to transfer")

    def apply(self):
        self.el("execute").click()
        expect(self.el("received")).to_contain_text("4 centroids received")


@pytest.fixture
def ui(browser, desk):
    page = browser.new_page()
    page.set_default_timeout(7000)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    html = (Path(__file__).resolve().parents[2] / "experiments/je-demo/brain_demo.html").read_text(encoding="utf8")
    # Serve the original production HTML. Dispatch its authenticated HTTP calls
    # into the same FastAPI routes as production, without contacting a live tenant.
    def relay(route):
        req = route.request
        url = urlsplit(req.url)
        path = url.path.removeprefix("/jm") + (("?" + url.query) if url.query else "")
        headers = {k:v for k,v in req.headers.items() if k in {"authorization","content-type","idempotency-key"}}
        response = desk.client.request(req.method, path, content=req.post_data, headers=headers)
        route.fulfill(status=response.status_code, body=response.content, content_type="application/json")

    page.route("https://cdnjs.cloudflare.com/**", lambda route: route.abort())
    page.route("https://dlj.dakshineshwari.net/jm/**", relay)
    page.route("https://dlj.dakshineshwari.net/demo/brain_demo.html", lambda route: route.fulfill(body=html, content_type="text/html"))
    try:
        page.goto("https://dlj.dakshineshwari.net/demo/brain_demo.html")
        page.locator("#api-key").fill("demo-owner-a")
        page.get_by_role("button", name="Connect", exact=True).click()
        expect(page.locator("#status-text")).to_have_text("Connected")
        center = Center(page, desk)
        center.show()
        yield center
        assert not errors
    finally:
        page.close()


def test_readiness_stats(ui):
    expect(ui.el("stats")).to_have_text("0 verified · Accuracy unavailable")
    expect(ui.el("gates")).to_contain_text("exception · CLOSED")


def test_progress_fraction(ui):
    ui.desk.earn(13)
    ui.el("refresh").click()
    expect(ui.el("fraction")).to_have_text("13 / 50")
    expect(ui.el("ring")).to_have_attribute("aria-valuenow","13")
    assert ui.el("ring").evaluate("e => e.style.getPropertyValue('--progress')") == "26%"


def test_ready_badge(ui):
    ui.qualify()
    expect(ui.el("execute")).to_be_enabled()
    expect(ui.el("gates")).to_contain_text("routine · OPEN")


def test_desktop_comparison(ui):
    donor, target = [e.bounding_box() for e in ui.page.locator(".tc-compare article").all()]
    assert donor["x"] < target["x"] and donor["y"] == target["y"]
    expect(ui.el("factors")).to_have_text("Severity · 4 vectors")


def test_estimated_shadow_period(ui):
    expect(ui.el("estimate")).to_have_text("No recorded donor gate opening.")
    ui.qualify()
    expect(ui.el("estimate")).to_contain_text("~20 decisions")


def test_empty_history(ui):
    expect(ui.el("history")).to_have_text("No transfers yet")


def test_history_columns(ui):
    ui.desk.apply()
    ui.el("refresh").click()
    expect(ui.el("history").locator("th")).to_have_text(["Date","Donor → target","Centroids","Recipient gates now"])
    expect(ui.el("history")).to_contain_text("North desk → South desk")


def test_live_gate_badges(ui):
    ui.desk.apply()
    ui.desk.earn(20, ui.desk.target)
    ui.el("refresh").click()
    expect(ui.el("history").locator(".tc-open")).to_have_text("✓ routine OPEN")
    expect(ui.el("history").locator(".tc-closed")).to_have_text("◷ exception CLOSED")


def test_mobile_layout(ui):
    ui.page.set_viewport_size({"width":375,"height":680})
    donor, target = [e.bounding_box() for e in ui.page.locator(".tc-compare article").all()]
    assert donor["x"] == target["x"] and donor["y"] < target["y"]
    assert ui.page.evaluate("document.documentElement.scrollWidth === innerWidth")


def test_dark_ring(ui):
    ui.page.emulate_media(color_scheme="dark")
    expect(ui.el("ring")).to_be_visible()
    assert "conic-gradient" in ui.el("ring").evaluate("e=>getComputedStyle(e).backgroundImage")


def test_full_flow_animation_and_independent_prior(ui):
    ui.qualify()
    ui.page.evaluate("""() => {
        window.transferFrames = [];
        document.querySelector('#tc-path').addEventListener('animationstart', e => window.transferFrames.push(e.animationName));
    }""")
    ui.apply()
    ui.page.wait_for_function("window.transferFrames.length === 3")
    expect(ui.el("history")).to_contain_text("routine CLOSED")
    assert ui.desk.score(ui.desk.target)["action"] == "accept"
    assert len(ui.desk.history()["transfers"]) == 1


def test_existing_target_requires_consent(ui):
    ui.qualify()
    ui.desk.earn(2, ui.desk.target)
    ui.el("refresh").click()
    expect(ui.el("to-stats")).to_contain_text("2 decisions · 2 verified")
    expect(ui.el("execute")).to_be_disabled()
    ui.el("overwrite").check()
    ui.apply()
    expect(ui.el("to-stats")).to_contain_text("2 decisions · 0 verified")


def test_unqualified_button_disabled(ui):
    expect(ui.el("badge")).to_have_text("Needs 50 more verifications")
    expect(ui.el("execute")).to_be_disabled()


def test_closed_donor_even_with_enough_outcomes(ui):
    ui.desk.earn(50, wrong=True)
    ui.el("refresh").click()
    expect(ui.el("badge")).to_have_text("Needs an open category gate")
    expect(ui.el("execute")).to_be_disabled()


def test_history_target_navigation(ui):
    ui.desk.apply()
    ui.el("refresh").click()
    ui.el("history").get_by_role("button",name="South desk").click()
    expect(ui.el("donor")).to_have_value(ui.desk.target)
    expect(ui.el("from")).to_have_text("South desk")
    assert ui.page.evaluate("spaceId") == ui.desk.target
    expect(ui.el("badge")).to_have_text("Needs 50 more verifications")


def test_multiple_transfers(ui):
    ui.qualify()
    ui.apply()
    west = ui.desk.create("West desk")
    ui.el("refresh").click()
    ui.el("target").select_option(west)
    expect(ui.el("to")).to_have_text("West desk")
    ui.apply()
    expect(ui.el("history").locator("tbody tr")).to_have_count(2)
    expect(ui.el("history").locator("tbody tr").first).to_contain_text("West desk")


def test_scrollable_mobile_preview(ui):
    ui.page.set_viewport_size({"width":375,"height":640})
    expect(ui.el("preview")).to_be_visible()
    ui.el("preview").focus()
    assert ui.el("preview").evaluate("e => getComputedStyle(e).overflowY") == "auto"
    ui.desk.apply()
    ui.el("refresh").click()
    expect(ui.el("history").locator("table")).to_be_visible()
    assert ui.el("history").evaluate("e => {e.scrollLeft = 100;return e.scrollLeft > 0}")


def test_incompatible_target(ui):
    ui.qualify()
    other = ui.desk.create("Different schema", factors=["priority"])
    ui.el("refresh").click()
    ui.el("target").select_option(other)
    expect(ui.el("compat")).to_contain_text("mapping missing")
    expect(ui.el("execute")).to_be_disabled()
