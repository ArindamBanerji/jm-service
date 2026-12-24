"""Open the four standalone pages and exercise the suite without a tenant."""
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright


DEMO = Path(__file__).resolve().parents[1]
HF = "https://abanerji-rgi-demo.static.hf.space/"
PAGES = ("index.html", "brain_demo.html", "expert.html")


@pytest.mark.parametrize("width", [1280, 375])
def test_demo_journey(width):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 812})
        # Keep the published landing hrefs intact and resolve their destinations
        # from this checkout so the test also works before publication.
        page.route("https://**/*", lambda route: route.abort())
        page.route(HF + "*.html", lambda route: route.fulfill(
            path=DEMO / route.request.url.rsplit("/", 1)[1], content_type="text/html"))
        for name in (*PAGES, "brain.html"):
            url = (DEMO / name).as_uri()
            page.goto(url)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if name == "brain.html":
                expect(page.locator(".jm-nav")).to_have_count(0)
                expect(page.locator(".hero h1")).to_be_in_viewport()
                links = page.get_by_role("navigation", name="Explore the JM demos").get_by_role("link")
                expect(links).to_have_count(3)
                for i, dest in enumerate(PAGES):
                    expect(links.nth(i)).to_have_attribute("href", HF + dest)
                    links.nth(i).click()
                    expect(page).to_have_url(HF + dest)
                    expect(page.locator(".jm-nav [aria-current=page]")).to_have_attribute("href", dest)
                    page.goto(url)
                continue
            expect(page.locator(".jm-nav")).to_be_in_viewport()
            expect(page.locator(".jm-nav [aria-current=page]")).to_have_attribute("href", name)
            subtitle = page.locator("h1 + p").first
            expect(subtitle).to_be_in_viewport()
            for anchor in page.locator(".jm-nav a").all():
                bounds = anchor.bounding_box()
                assert bounds and bounds["height"] >= 44
                if width == 375:
                    assert bounds["width"] >= 44
                    assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width
            for selector in (".jm-nav a[href$='.html']", ".jm-explore a"):
                anchors = page.locator(selector)
                assert anchors.count() == (4 if selector.startswith(".jm-nav") else 2)
                for index in range(anchors.count()):
                    anchor = anchors.nth(index)
                    dest = anchor.get_attribute("href")
                    anchor.click()
                    expect(page).to_have_url((DEMO / dest).as_uri())
                    expect(page.get_by_role("heading", level=1).first).to_be_visible()
                    page.goto(url)
            if name == "expert.html":
                page.locator('a[href="brain_demo.html#sample"]').click()
                expect(page.locator("#sample-case")).to_be_visible()
        page.goto((DEMO / "brain_demo.html").as_uri())
        page.get_by_role("button", name="Use demo data").click()
        page.locator("#sample-case").select_option("2")
        page.get_by_text("Reveal verified outcome", exact=True).click()
        expect(page.locator("#sample-card details p")).to_have_text("Refer to specialist")
        page.locator("#tour-start").click()
        for n, tab in enumerate(("setup", "score", "gate", "feedback", "drift", "comparison"), 1):
            expect(page.locator("#tabs .active")).to_have_attribute("data-tab", tab)
            expect(page.locator("#tour-tip")).to_be_visible()
            expect(page.locator("#tour-step")).to_contain_text(f"Step {n} of 6")
            page.locator("#tour-next").click()
        expect(page.locator("#tour-bar")).to_be_hidden()
        page.locator("#tour-start").click()
        page.locator("#tabs .tour-next").click()
        expect(page.locator("#tour-step")).to_contain_text("Step 2 of 6")
        page.locator("#tour-end").click()
        expect(page.locator("#tour-tip")).to_be_hidden()
        page.locator("#exit-sample").click()
        expect(page.locator("#api-key")).to_be_visible()
        browser.close()
