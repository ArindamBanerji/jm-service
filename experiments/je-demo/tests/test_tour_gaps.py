"""Regression coverage for the nine-stop Enterprise Brain journey tour."""

from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright


DEMO = Path(__file__).resolve().parents[1]
STOPS = (
    "setup",
    "score",
    "gate",
    "entity-memory",
    "feedback",
    "drift",
    "capital",
    "decision-chain",
    "policy-switch",
)


@pytest.mark.parametrize("width", [1280, 375])
def test_nine_stop_tour_and_unguided_hint(width: int) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 812})
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("https://**/*", lambda route: route.abort())
        page.goto((DEMO / "brain_demo.html").as_uri())

        expect(page.locator("#tour-hint")).to_be_visible()
        page.locator("#tour-hint-start").click()
        expect(page.locator("#tour-hint")).to_be_hidden()

        for number, tab in enumerate(STOPS, 1):
            expect(page.locator("#tabs .active")).to_have_attribute("data-tab", tab)
            expect(page.locator("#tour-step")).to_contain_text(f"Step {number} of 9")
            if number < 9:
                expect(page.locator("#tour-next")).to_have_text("Next →")
            else:
                expect(page.locator("#tour-next")).to_have_text("Finish tour")
            page.locator("#tour-next").click()

        expect(page.locator("#tour-bar")).to_be_hidden()
        assert not errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()
