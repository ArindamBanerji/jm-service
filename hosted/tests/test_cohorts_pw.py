"""Browser interactions use the real hosted API and a disposable SQLite tenant."""

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_cohorts import AGENTS, data  # noqa: F401

PAGE = "http://localhost/brain_demo.html"
HTML = Path(__file__).resolve().parents[2] / "experiments/je-demo/brain_demo.html"


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        yield browser


@pytest.fixture
def demo(chromium, data):
    with chromium.new_context() as context:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def handle(route):
            req = route.request
            url = urlsplit(req.url)
            if req.url == PAGE:
                route.fulfill(path=str(HTML), content_type="text/html")
            elif url.path.startswith("/jm/"):
                path = url.path.removeprefix("/jm") + ("?" + url.query if url.query else "")
                result = data.client.get(path, headers=data.headers)
                route.fulfill(status=result.status_code, body=result.content, content_type="application/json")
            else:
                route.abort()

        page.route("**/*", handle)

        def start(seed=True, mobile=False, dark=False):
            if seed:
                data.seed(AGENTS[0], 18, 2, age=9)
                data.seed(AGENTS[0], 9, 1)
                data.seed(AGENTS[1], 9, 1, age=9, category="urgent")
                data.seed(AGENTS[1], 2, 8, category="urgent")
                data.seed(AGENTS[2], 7, 3)
            if mobile:
                page.set_viewport_size({"width": 375, "height": 812})
            if dark:
                page.emulate_media(color_scheme="dark")
            page.goto(PAGE)
            page.locator("#api-key").fill("local-fixture")
            page.get_by_role("button", name="Connect", exact=True).click()
            page.get_by_role("button", name="Cohort Health", exact=True).click()
            expect(page.locator("#co-source")).to_have_text("Connected space")
            expect(page.locator(".co-bar")).to_have_count(3 if seed else 0)
            return page

        yield start
        assert not errors, errors


def test_bars(demo):
    p = demo()
    expect(p.locator(".co-bar").first).to_contain_text(AGENTS[0])
    expect(p.locator("#co-summary")).to_have_text(
        "3 agents · Average accuracy 75% (weighted by verified decisions)"
    )


@pytest.mark.parametrize("i,band", [(0, "good"), (1, "low"), (2, "fair")])
def test_color(demo, i, band):
    bar = demo().locator(".co-bar." + band)
    expect(bar).to_contain_text(AGENTS[i])
    expect(bar.locator("i")).to_be_visible()


def test_alert_badge(demo):
    p = demo()
    alerts = p.locator(".co-alert")
    expect(alerts.first).to_contain_text("⚠")
    expect(p.locator("#co-badge")).to_have_text(str(alerts.count()))


def test_detail_opens(demo):
    p = demo()
    p.locator(".co-bar").first.click()
    expect(p.locator("#co-detail")).to_be_visible()
    expect(p.locator("#co-title")).to_have_text(AGENTS[0])


def test_per_category_and_gate(demo):
    p = demo()
    p.locator(".co-bar").first.click()
    expect(p.locator("#co-breakdown")).to_contain_text("routine · 90% · OPEN")


def test_windows(demo):
    p = demo()
    p.locator(".co-bar").first.click()
    expect(p.locator(".co-window")).to_have_count(10)


def test_dark(demo):
    p = demo(dark=True)
    colors = p.locator(".co-bar").first.evaluate(
        "e=>[getComputedStyle(e).color,getComputedStyle(e).backgroundColor]"
    )
    assert colors == ["rgb(226, 232, 240)", "rgb(30, 41, 59)"]


def test_mobile_layout(demo):
    p = demo(mobile=True)
    assert p.locator(".co-grid").evaluate(
        "e=>e.children[1].offsetTop>=e.children[0].offsetTop+e.children[0].offsetHeight"
    )


def test_empty(demo):
    p = demo(seed=False)
    expect(p.locator("#co-bars")).to_have_text("No agents in this period.")
    expect(p.locator("#co-alerts")).to_have_text("No active alerts.")


def test_simulation_available(demo):
    p = demo(seed=False)
    expect(p.locator("#co-add")).to_be_enabled()
    expect(p.locator("#co-detect")).to_be_disabled()


def test_full_drilldown(demo):
    p = demo()
    p.locator(".co-bar").last.click()
    expect(p.locator("#co-count")).to_contain_text("10 decisions · 10 verified")
    expect(p.locator("#co-windows").locator("i")).to_have_count(10)
    p.locator("#co-close").click()
    expect(p.locator("#co-detail")).to_be_hidden()


def test_regression_simulation(demo):
    p = demo()
    p.locator("#co-add").click()
    expect(p.locator("#co-summary")).to_contain_text("90%")
    expect(p.locator(".co-bar").last).to_contain_text("70%")
    p.locator("#co-threshold").fill("20")
    p.locator("#co-detect").click()
    expect(p.locator("#co-badge")).to_have_text("0")
    p.locator("#co-threshold").fill("10")
    p.locator("#co-detect").click()
    p.locator(".co-alert").click()
    expect(p.locator('.co-bar[aria-pressed="true"]')).to_contain_text("Regression agent 1")
    p.locator("#co-recover").click()
    expect(p.locator("#co-badge")).to_have_text("0")
    p.locator("#co-refresh").click()
    expect(p.locator(".co-bar")).to_have_count(3)


def test_example_alerts(demo):
    page = demo()
    page.locator("#co-example").click()
    expect(page.locator("#co-badge")).to_have_text("4")
    expect(page.locator(".co-alert")).to_have_count(4)
    for label in ("Agent West", "Agent East", "Night shift", "New hires"):
        expect(page.locator(".co-alert").filter(has_text=label)).to_have_count(1)
    page.locator(".co-bar").filter(has_text="New hires").click()
    expect(page.locator("#co-count")).to_contain_text("100 decisions · 20 verified")


def test_category_filter(demo):
    p = demo()
    p.locator("#co-category").select_option("urgent")
    expect(p.locator(".co-bar")).to_have_count(1)
    expect(p.locator(".co-bar")).to_contain_text(AGENTS[1])


def test_period_toggle(demo):
    p = demo()
    p.locator("#co-period").select_option("7d")
    expect(p.locator(".co-bar.low")).to_contain_text("20%")
    p.locator("#co-period").select_option("30d")
    expect(p.locator(".co-bar.low")).to_contain_text("55%")


def test_live_alert_resolves(demo, data):
    p = demo()
    expect(p.locator(".co-alert").filter(has_text="accuracy_drop")).to_have_count(1)
    data.seed(AGENTS[1], 80, category="urgent")
    p.locator("#co-refresh").click()
    expect(p.locator(".co-alert").filter(has_text="accuracy_drop")).to_have_count(0)


def test_scroll_alerts(demo, data):
    p = demo()
    for agent in AGENTS[3:16]:
        data.seed(agent, 1, age=12)
    p.locator("#co-refresh").click()
    expect(p.locator(".co-alert").filter(has_text="stale")).to_have_count(13)
    assert p.locator("#co-alerts").evaluate("e=>e.scrollHeight>e.clientHeight")


def test_alert_selects_stale_outside_period(demo, data):
    p = demo()
    data.seed(AGENTS[4], 1, age=40)
    p.locator("#co-refresh").click()
    p.locator(".co-alert").filter(has_text="stale").click()
    expect(p.locator("#co-period")).to_have_value("all")
    expect(p.locator('.co-bar[aria-pressed="true"]')).to_contain_text(AGENTS[4])


def test_mobile_detail(demo):
    p = demo(mobile=True)
    p.locator(".co-bar").first.click()
    box = p.locator("#co-detail").bounding_box()
    assert box == pytest.approx({"x": 0, "y": 0, "width": 375, "height": 812}, abs=0.5)
