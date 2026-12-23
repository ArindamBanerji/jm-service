"""Capture the repository demo and the served product shell against the selected tenant."""
from __future__ import annotations

from pathlib import Path
import json
from html import escape

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
from fixtures.common import DemoError, Scenario

TABS = {"eb01": "transfer-center", "eb02": "gate", "eb03": "chaining",
        "eb04": "gate", "eb05": "gate", "eb06": "cohorts"}


def capture(case: Scenario, directory: Path) -> list[str]:
    directory.mkdir(parents=True, exist_ok=True)
    tab = TABS[case.code]
    role = next(iter(case.spaces))
    sid = case.spaces[role]
    html = Path(__file__).with_name("brain_demo.html").read_text(encoding="utf-8")
    # Serve the actual demo source at the chosen origin, using its configured API mount.
    html = html.replace("<head>", f'<head><meta name="jm-api-base" content="{escape(case.api.v1, quote=True)}">', 1)
    html = html.replace('BASE_ROOT + "/jm/health"', json.dumps(case.api.root + "/health"))
    files = [directory / f"{case.code}_{step}.png" for step in ("brain", "space")]
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            location = case.api.origin + "/sd15-capture/brain_demo.html"
            page.route(location, lambda route: route.fulfill(content_type="text/html", body=html,
                       headers={"Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'"}))
            page.goto(location)
            page.locator("#api-key").fill(case.api.key)
            page.evaluate("connect()")
            expect(page.locator("#status-text")).to_have_text("Connected")
            page.locator("#api-key").fill("")
            page.evaluate("id => { spaceId=id }", sid)
            page.locator(f'[data-tab="{tab}"]').click()
            if tab == "gate":
                page.evaluate("refreshGate()")
                expect(page.locator("#gate-display")).to_contain_text(case.data["spaces"][role]["categories"][0])
            elif tab == "chaining":
                page.locator("#chain-source").select_option(sid)
                expect(page.locator("#chain-monitor")).to_contain_text("propagated")
            elif tab == "transfer-center":
                donor = page.locator("#tc-donor")
                expect(donor.locator("option").first).to_be_attached(timeout=30000)
                if donor.input_value() != sid:
                    donor.select_option(sid)
                expect(page.locator("#tc-stats")).to_contain_text("50", timeout=30000)
                target = page.locator("#tc-target")
                if target.input_value() != case.spaces["recipient"]:
                    target.select_option(case.spaces["recipient"])
                expect(page.locator("#tc-to")).to_contain_text(case.data["spaces"]["recipient"]["name"], timeout=30000)
            else:
                expect(page.locator("#co-alerts")).to_contain_text(case.data["agents"]["rep_003"][:8])
            page.screenshot(path=str(files[0]), full_page=True)
            detail_role = {"eb01": "recipient", "eb02": "new_policy", "eb03": "ap"}.get(case.code, role)
            page.goto(case.api.origin + "/jm/brain/spaces/" + case.spaces[detail_role])
            page.get_by_label("Tenant API key").fill(case.api.key)
            page.get_by_role("button", name="Connect", exact=True).click()
            expect(page.get_by_role("navigation", name="Breadcrumb")).to_contain_text(case.data["spaces"][detail_role]["name"])
            expect(page.locator("main h1")).to_be_visible()
            page.wait_for_load_state("networkidle")
            gate = page.get_by_role("navigation", name="Space sections").get_by_role("link", name="gate", exact=True)
            if case.code in {"eb01", "eb02", "eb04", "eb05"} and gate.count():
                gate.click()
                page.wait_for_load_state("networkidle")
            page.screenshot(path=str(files[1]), full_page=True)
            browser.close()
    except (PlaywrightError, AssertionError) as exc:
        raise DemoError("Screenshot failed for " + case.code + ": " + str(exc).replace(case.api.key, "[redacted]")) from None
    return [str(p) for p in files]
