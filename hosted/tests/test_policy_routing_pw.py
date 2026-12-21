"""Chromium drives the shipped page; HTTP requests run against the migrated hosted API."""
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_policy_routing import api, create, route, score, verify  # noqa: F401

HTML = Path(__file__).resolve().parents[2] / "experiments/je-demo/expert.html"
PAGE = "http://localhost/expert.html"
CUT = "2025-01-01"
LAST = "2024-12-31"


@pytest.fixture(scope="module")
def chromium():
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        yield browser


@pytest.fixture
def demo(chromium, api):
    client, headers = api
    with chromium.new_context() as context:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def deliver(request_route):
            req = request_route.request
            url = urlsplit(req.url)
            if url.path == "/expert.html":
                request_route.fulfill(path=str(HTML), content_type="text/html")
            elif url.path.startswith("/jm/v1/"):
                auth = dict(headers)
                for name in ("idempotency-key", "content-type"):
                    if name in req.headers:
                        auth[name] = req.headers[name]
                endpoint = url.path.removeprefix("/jm") + ("?" + url.query if url.query else "")
                result = client.request(req.method, endpoint, headers=auth, content=req.post_data_buffer)
                request_route.fulfill(status=result.status_code, body=result.content, content_type="application/json")
            else:
                request_route.abort()
        page.route("**/*", deliver)

        def open_demo(seed=True, trained=False, gap=False, mobile=False, dark=False):
            if seed:
                old = create(api, "Winter policy", None, LAST if gap else CUT)
                if trained:
                    for _ in range(25):
                        issued = score(api, "2024-12-20").json()
                        assert verify(api, old["id"], issued).is_success
                create(api, "Spring policy", CUT)
            if mobile:
                page.set_viewport_size({"width": 375, "height": 800})
            if dark:
                page.emulate_media(color_scheme="dark")
            page.goto(PAGE + "#policy-versions")
            page.get_by_label("Demo API key").fill("local-policy-fixture")
            page.get_by_role("button", name="Connect", exact=True).click()
            if seed:
                expect(page.locator(".policy-range")).to_have_count(2)
            else:
                expect(page.locator("#policy-selected")).to_have_text("No policy versions configured.")
            return page
        yield open_demo
        assert not errors, errors


def select(page, day):
    page.locator("#policy-day").fill(day)


def test_timeline(demo):
    page = demo()
    expect(page.locator(".policy-range")).to_have_text(["Winter policy", "Spring policy"])


def test_today_marker(demo):
    expect(demo().locator("#policy-today")).to_be_visible()


def test_date_picker(demo):
    page = demo()
    select(page, LAST)
    expect(page.locator("#policy-day")).to_have_value(LAST)


def test_selected_highlight(demo):
    page = demo()
    select(page, LAST)
    expect(page.locator('.policy-range[aria-current="true"]')).to_have_text("Winter policy")


def test_comparison(demo):
    cards = demo().locator("#policy-comparison article")
    expect(cards).to_have_count(2)
    expect(cards.first).to_contain_text("0 verified")


def test_score_enabled(demo):
    page = demo()
    select(page, CUT)
    expect(page.locator("#policy-score")).to_be_enabled()


def test_clear_date(demo):
    page = demo()
    select(page, "")
    expect(page.locator("#policy-score")).to_be_disabled()


def test_mobile_scroll(demo):
    scroll = demo(mobile=True).locator("#policy-scroll")
    assert scroll.evaluate("e => e.clientWidth <= 375 && e.scrollWidth > e.clientWidth")


def test_dark_ranges(demo):
    page = demo(dark=True)
    expect(page.locator('.policy-range[aria-current="true"]')).to_have_css("background-color", "rgb(166, 234, 209)")
    expect(page.locator('.policy-range[aria-current="false"]')).to_have_css("color", "rgb(241, 246, 250)")


def test_empty(demo):
    page = demo(seed=False)
    expect(page.locator("#policy-score")).to_be_disabled()
    expect(page.locator(".policy-range")).to_have_count(0)


def test_gap(demo):
    page = demo(gap=True)
    select(page, LAST)
    expect(page.locator("#policy-selected")).to_have_text("No policy covers this date.")
    expect(page.locator("#policy-score")).to_be_disabled()


def test_example(demo):
    page = demo()
    page.get_by_text("Example policy change", exact=True).click()
    expect(page.get_by_text("200 decisions verified over six months.")).to_be_visible()


@pytest.mark.parametrize("day,policy", [(LAST, "Winter policy"), (CUT, "Spring policy"), ("2025-01-02", "Spring policy")])
def test_score_boundary(demo, day, policy):
    page = demo()
    select(page, day)
    expect(page.locator("#policy-selected")).to_contain_text(policy)
    page.locator("#policy-score").click()
    expect(page.locator("#policy-result")).to_contain_text(policy + " recommended")


def test_full_policy_switch(demo):
    page = demo(trained=True)
    old, new = page.locator("#policy-comparison article").all()
    expect(old).to_contain_text("OPEN")
    before = old.inner_text()
    select(page, LAST)
    expect(page.locator("#policy-selected")).to_contain_text("Winter policy")
    select(page, CUT)
    expect(page.locator("#policy-selected")).to_contain_text("Spring policy")
    expect(new).to_contain_text("CLOSED")
    page.locator("#policy-score").click()
    page.locator("#policy-verify").click()
    expect(new).to_contain_text("1 verified")
    assert old.inner_text() == before


def test_change_date_drops_pending_receipt(demo):
    page = demo()
    page.locator("#policy-score").click()
    expect(page.locator("#policy-verify")).to_be_enabled()
    select(page, LAST)
    expect(page.locator("#policy-verify")).to_be_disabled()


def test_create_from_empty(demo):
    page = demo(seed=False)
    page.get_by_text("Manage policy versions", exact=True).click()
    page.locator("#policy-name").fill("Pilot")
    page.locator("#policy-from").fill(CUT)
    page.get_by_role("button", name="Create policy", exact=True).click()
    expect(page.locator(".policy-range")).to_have_text("Pilot")
    expect(page.locator("#policy-selected")).to_contain_text("Pilot")


def test_delete_expired(demo):
    page = demo()
    select(page, LAST)
    page.get_by_text("Manage policy versions", exact=True).click()
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#policy-delete").click()
    expect(page.locator(".policy-range")).to_have_text(["Spring policy"])
    expect(page.locator("#policy-selected")).to_contain_text("No policy covers")


def test_refresh_after_external_delete(demo, api):
    page = demo()
    old = route(api, LAST).json()["id"]
    assert api[0].delete("/v1/spaces/" + old, headers=api[1]).status_code == 204
    page.locator("#policy-refresh").click()
    expect(page.locator(".policy-range")).to_have_text(["Spring policy"])
