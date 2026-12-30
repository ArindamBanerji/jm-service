import asyncio

import pytest
import pytest_asyncio
from playwright.async_api import async_playwright, expect

BASE = "https://dlj.dakshineshwari.net/jm/brain"
pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest.fixture(scope="module")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="module")
async def browser():
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        yield b
        await b.close()


@pytest_asyncio.fixture(loop_scope="module")
async def page(browser):
    ctx = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    )
    p = await ctx.new_page()
    yield p
    await ctx.close()


class TestOnboarding:
    async def test_loads(self, page):
        await page.goto(f"{BASE}/#onboarding", timeout=15000)
        await expect(page.locator("input[type='email']")).to_be_visible()

    async def test_branding(self, page):
        await page.goto(f"{BASE}/#onboarding", timeout=15000)
        await expect(page.get_by_role("heading", name="Judgment Evals")).to_be_visible()

    async def test_value_prop(self, page):
        await page.goto(f"{BASE}/#onboarding", timeout=15000)
        for text in ("10,000", "One decision space", "Under 15ms", "Free forever"):
            await expect(page.locator("main")).to_contain_text(text)

    async def test_no_dark_mode(self, page):
        await page.emulate_media(color_scheme="dark")
        await page.goto(f"{BASE}/#onboarding", timeout=15000)
        await expect(page.locator("html")).to_have_css("color-scheme", "light")
        assert "prefers-color-scheme: dark" not in await page.content()

    async def test_rgi_link(self, page):
        await page.goto(f"{BASE}/#onboarding", timeout=15000)
        await expect(page.locator("footer a")).to_have_attribute("href", "https://rgi.dakshineshwari.net/")

    async def test_mobile_responsive(self, page):
        await page.set_viewport_size({"width": 375, "height": 812})
        await page.goto(f"{BASE}/#onboarding", timeout=15000)
        await expect(page.locator("input[type='email']")).to_be_visible()
        assert await page.evaluate("document.documentElement.scrollWidth") <= 375

    async def test_registration_handoff(self, page):
        # Intercept registration and workspace reads before interacting with the deployed UI.
        await page.route("**/jm/register", lambda r: r.fulfill(status=201, json={"api_key": "fixture-key"}))
        await page.route("**/jm/v1/**", lambda r: r.fulfill(json={"items": [], "next_cursor": None}))
        await page.route("**/jm/v1/eval-agents", lambda r: r.fulfill(json=[]))
        await page.route("**/jm/v1/usage", lambda r: r.fulfill(json={"plan": "free", "scored": 0, "quota": 10000}))
        await page.goto(f"{BASE}/#onboarding", timeout=15000)
        await page.get_by_label("Email address").fill("fixture@example.invalid")
        await page.get_by_role("button", name="Create free account").click()
        await expect(page.locator("code").filter(has_text="fixture-key")).to_be_visible()
        await expect(page.get_by_role("button", name="Copy API key")).to_be_visible()
        await expect(page.locator("main")).to_contain_text("python je_quickstart.py")
        for label, url in (
            ("Open the Colab notebook", "https://colab.research.google.com/drive/18KgccfIWcgqteSIHwE7_2M5jSUCJxvpr"),
            ("Read the docs", "https://rgi.dakshineshwari.net/judgment-evals/"),
        ):
            await expect(page.get_by_role("link", name=label)).to_have_attribute("href", url)
        await page.get_by_role("link", name="Open dashboard").click()
        await expect(page.get_by_role("link", name="Python quickstart")).to_be_visible()
        await page.get_by_role("link", name="Create new space").click()
        await expect(page.get_by_label("Space name")).to_be_visible()


class TestDashboard:
    async def test_loads(self, page):
        await page.goto(f"{BASE}/#dashboard", timeout=15000)
        await expect(page.locator("main")).to_contain_text("Already have a key?")
        assert len(await page.inner_text("body")) > 100

    async def test_has_nav(self, page):
        await page.goto(f"{BASE}/#dashboard", timeout=15000)
        nav = page.get_by_role("navigation", name="Main navigation")
        for label in ("Dashboard", "Spaces", "API Keys", "Docs", "Pricing"):
            await expect(nav.get_by_role("link", name=label, exact=True)).to_be_visible()


class TestNavigation:
    async def test_all_routes(self, page):
        for route in ["#onboarding", "#dashboard", "#spaces", "#keys"]:
            await page.goto(f"{BASE}/{route}", timeout=15000)
            await expect(page.locator("main")).to_be_visible()
            assert len(await page.inner_text("body")) > 50, f"Route {route} has no content"
            if route != "#onboarding":
                label = {"#dashboard": "Dashboard", "#spaces": "Spaces", "#keys": "API Keys"}[route]
                await expect(page.get_by_role("link", name=label, exact=True)).to_have_attribute("aria-current", "page")
