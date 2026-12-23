"""Walk the frozen example and compare its controls with an isolated live workspace."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from expertise_host import workspace

DEMO = Path(__file__).resolve().parents[1]
SHOTS = DEMO / "artifacts" / "screenshots" / "expertise"


@pytest.fixture(scope="module")
def pilot() -> Iterator[dict[str, str]]:
    with workspace() as seed:
        yield seed


@pytest.fixture(scope="module")
def chromium() -> Iterator[Browser]:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def tab(pilot: dict[str, str], chromium: Browser) -> Iterator[Page]:
    page = chromium.new_page()
    html = (
        (DEMO / "brain_demo.html")
        .read_text(encoding="utf-8")
        .replace("<head>", '<head><meta name="jm-api-base" content="/jm/v1">', 1)
    )
    url = pilot["origin"] + "/du34/brain_demo.html"
    page.route(url, lambda route: route.fulfill(body=html, content_type="text/html"))
    page.route("https://**/*", lambda route: route.abort())
    page.goto(url)
    page.get_by_role("button", name="Expertise Scavenging", exact=True).click()
    try:
        yield page
    finally:
        page.close()


def button(tab: Page, label: str) -> None:
    tab.locator("#panel-expertise-scavenging").get_by_role(
        "button", name=label, exact=True
    ).click()


def test_preview_reports_established_skips(tab: Page) -> None:
    button(tab, "Run dry scan")
    expect(tab.locator("#xs-stage")).to_contain_text("one established subject skipped")
    expect(tab.locator("#xs-stage")).to_contain_text("Zero ingested")


def test_primary_control_remains_unchanged(tab: Page) -> None:
    for step in (
        "Run dry scan",
        "Select eligible candidate",
        "Review case disposition",
        "Record observed outcome",
        "Verify fifth primary outcome",
    ):
        button(tab, step)
        expect(tab.locator("#xs-control")).to_have_text("Standard review")
    expect(tab.locator("#xs-stage")).to_contain_text(
        "Established — advisory no longer active"
    )


def test_defer_does_not_post_outcome(tab: Page) -> None:
    requests = []
    tab.on("request", lambda r: requests.append(r.method))
    for step in ("Run dry scan", "Select eligible candidate", "Defer review"):
        button(tab, step)
    expect(tab.locator("#xs-stage")).to_contain_text("Review deferred")
    assert "POST" not in requests
    button(tab, "Resume review")
    expect(tab.locator("#xs-stage")).to_contain_text("Pending human review")


def test_stale_preview_offers_rescan(tab: Page) -> None:
    button(tab, "Run dry scan")
    button(tab, "Expire preview")
    expect(tab.locator("#xs-stage")).to_contain_text("Preview expired")
    button(tab, "Rescan source")
    expect(tab.locator("#xs-stage")).to_contain_text("Zero ingested")


def test_research_chart_uses_its_own_baseline(tab: Page) -> None:
    plot = tab.get_by_role("img", name="Frozen R squared series", exact=False)
    expect(plot).to_be_visible()
    card = tab.locator("article").filter(has=plot)
    expect(card).to_contain_text("Both series start at 0.718")
    expect(card).to_contain_text("0.003")
    expect(card).to_contain_text(
        "separate source-mixing experiment used a claims-only baseline of 0.726"
    )


def test_no_claim_of_live_r_squared_without_outcomes(
    tab: Page, pilot: dict[str, str]
) -> None:
    tab.locator('[data-tab="setup"]').click()
    tab.locator("#api-key").fill(pilot["key"])
    tab.get_by_role("button", name="Connect", exact=True).click()
    expect(tab.locator("#status-text")).to_have_text("Connected")
    tab.get_by_role("button", name="Expertise Scavenging", exact=True).click()
    button(tab, "Refresh live queue")
    expect(tab.locator("#xs-live")).to_have_text(
        "1 pending hints in the connected space."
    )
    expect(tab.locator("#xs-live")).not_to_contain_text("R²")


@pytest.mark.parametrize("width", [375, 768, 1440])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_responsive_provenance_capture(tab: Page, width: int, theme: str) -> None:
    tab.set_viewport_size({"width": width, "height": 900})
    tab.get_by_role("button", name="Expertise Scavenging", exact=True).click()
    tab.emulate_media(color_scheme=theme)  # type: ignore[arg-type]
    button(tab, "Run dry scan")
    button(tab, "Select eligible candidate")
    expect(tab.locator("#xs-stage")).to_contain_text("Extraction confidence 0.90")
    assert tab.evaluate("document.documentElement.scrollWidth") <= width
    SHOTS.mkdir(parents=True, exist_ok=True)
    tab.screenshot(
        path=SHOTS / f"demo_{width}_{theme}.jpg",
        full_page=True,
        type="jpeg",
        quality=85,
    )
