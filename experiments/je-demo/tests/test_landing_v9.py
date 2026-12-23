"""Offline browser checks for the standalone LP-9 product page."""
from pathlib import Path
import os

import pytest
from playwright.sync_api import expect, sync_playwright

DEMO = Path(__file__).resolve().parents[1]
LANDING = DEMO / "brain.html"


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [375, 768, 1440])
def test_landing_page(width, scheme):
    assert LANDING.stat().st_size < 500_000
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
        errors, remote_requests = [], []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("request", lambda request: remote_requests.append(request.url)
                if request.url.startswith(("http:", "https:")) else None)
        page.goto(LANDING.as_uri())
        expect(page.get_by_role("heading", level=1)).to_contain_text("Get Smarter With Use")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        ids = page.locator("[id]").evaluate_all("els => els.map(el => el.id)")
        assert len(ids) == len(set(ids))
        for href in page.locator('a[href^="#"]').evaluate_all("els => els.map(el => el.hash.slice(1))"):
            assert href in ids
        expect(page.get_by_role("tab")).to_have_count(4)
        for tab in page.get_by_role("tab").all():
            tab.click()
            expect(tab).to_be_focused()
            panel_id = tab.get_attribute("aria-controls")
            assert panel_id
            expect(page.get_by_role("tabpanel")).to_have_id(panel_id)
        for key, name in [("ArrowRight", "Insurance"), ("End", "DataOps"),
                          ("Home", "Insurance"), ("ArrowLeft", "DataOps"), ("Home", "Insurance")]:
            page.keyboard.press(key)
            expect(page.get_by_role("tab", name=name, exact=True)).to_be_focused()
        for anchor in ["scenarios", "pricing", "getting-started"]:
            page.goto(LANDING.as_uri() + "#" + anchor)
            expect(page.locator("#" + anchor)).to_be_in_viewport()
        expect(page.locator("#pricing .plan")).to_have_count(4)
        for name, price in [("Starter", "$99/mo"), ("Pro", "$299/mo")]:
            plan = page.locator(".plan").filter(has=page.get_by_role("heading", name=name))
            expect(plan.locator(".price")).to_have_text(price)
            href = plan.get_by_role("link").get_attribute("href")
            assert href and href.startswith("mailto:")
        assert page.locator("tbody tr > :is(th, td):not(:has(a[href]))").count() == 0
        assert page.locator("img:not([alt])").count() == 0
        assert page.locator("img").evaluate_all("""async imgs => {
          await Promise.all(imgs.map(img => {img.loading = 'eager'; return img.decode()}));
          return imgs.every(img => img.naturalWidth > 0 && img.src.startsWith('data:image/'));
        }""")
        for img in page.locator(".feature img").all():
            assert img.evaluate("img => img.naturalWidth <= 800 && img.src.startsWith('data:image/jpeg;')")
        urls = page.locator("a.vid").evaluate_all("els => els.map(a => a.href)")
        assert len(set(urls)) == 8
        old = browser.new_page()
        old.route("http*/**", lambda route: route.abort())
        old.goto((DEMO / "brain_landing_v8.html").as_uri(), wait_until="domcontentloaded")
        assert urls == old.locator("a.vid").evaluate_all("els => els.map(a => a.href)")
        target = os.getenv("LP9_SCREENSHOTS")
        if target and (width, scheme) in [(1440, "light"), (375, "dark")]:
            directory = Path(target)
            directory.mkdir(parents=True, exist_ok=True)
            for name in ["hero", "scenarios", "features", "pricing", "getting-started", "founder"]:
                section = page.locator(".hero" if name == "hero" else "#" + name)
                section.screenshot(path=str(directory / f"{name}-{width}-{scheme}.png"))
        assert not errors, errors
        assert not remote_requests, remote_requests
        browser.close()
