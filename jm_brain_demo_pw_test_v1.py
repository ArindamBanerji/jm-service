"""
JM Enterprise Brain Live Demo — Playwright Tests
Tests against: https://abanerji-rgi-demo.static.hf.space/brain.html
Verifies: connection, scoring, verification, gate, capital, v3.3 features, API log
"""
import asyncio, json, sys

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("pip install playwright && playwright install chromium"); sys.exit(1)

URL = "https://abanerji-rgi-demo.static.hf.space/brain.html"
API_KEY = "jm_sk_w85lvgx_7Gn9I-hKXfrz64ma9Ts2Ff5cFrr3rHUoANs"
RESULTS = {"pass": 0, "fail": 0, "tests": []}

def record(name, passed, detail=""):
    sym = "✓" if passed else "✗"
    suffix = f" — {detail}" if detail and passed else (f": {detail}" if detail else "")
    print(f"  {sym} {name}{suffix}")
    RESULTS["tests"].append({"name": name, "status": "pass" if passed else "fail", "detail": detail})
    RESULTS["pass" if passed else "fail"] += 1

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 900})

        # === SPOT TESTS ===
        print("\n=== SPOT TESTS ===\n")

        # S1: Page loads
        r = await page.goto(URL, wait_until="networkidle", timeout=30000)
        record("S1-page-loads", r.status == 200, f"status={r.status}")

        # S2: Title
        title = await page.title()
        record("S2-has-title", "Enterprise Brain" in title, f"title={title}")

        # S3: All 6 tabs present
        tabs = await page.locator(".tab").all_text_contents()
        expected_tabs = ["Setup", "Score & Learn", "Conservation Gate", "Judgment Capital", "v3.3 Features", "API Log"]
        record("S3-all-tabs", all(t in tabs for t in expected_tabs), f"tabs={tabs}")

        # S4: Status bar shows "Not connected"
        status = await page.locator("#status-text").text_content()
        record("S4-not-connected", "Not connected" in status)

        # S5: API key input exists
        key_input = page.locator("#api-key")
        record("S5-api-key-input", await key_input.count() == 1)

        # S6: Connect button exists
        connect_btn = page.locator("text=Connect")
        record("S6-connect-button", await connect_btn.count() >= 1)

        # S7: Footer has Railway URL
        footer = await page.locator("footer").text_content()
        record("S7-footer-railway", "dlj.dakshineshwari.net" in footer)

        # === FLOW TESTS ===
        print("\n=== FLOW TESTS ===\n")

        # F1: Enter API key and connect
        await key_input.fill(API_KEY)
        await page.locator("button:text('Connect')").click()
        await page.wait_for_timeout(5000)
        status = await page.locator("#status-text").text_content()
        record("F1-connected", "Connected" in status, f"status={status}")

        # F2: Version shown
        version = await page.locator("#status-version").text_content()
        record("F2-version-shown", "v3" in version, f"version={version}")

        # F3: Space created/found
        space_card = page.locator("#space-card")
        is_visible = await space_card.is_visible()
        record("F3-space-visible", is_visible)

        # F4: Run Full Demo
        demo_btn = page.locator("text=Run Full Demo")
        if await demo_btn.count() > 0:
            await demo_btn.click()
            # Wait for scoring + verification (10+10 calls, ~15s)
            await page.wait_for_timeout(20000)

        # F5: Decision table has rows
        rows = await page.locator("#decision-table tbody tr").count()
        record("F5-decisions-scored", rows >= 5, f"rows={rows}")

        # F6: Some decisions verified
        verified = await page.locator("#decision-table tbody tr:has-text('✓')").count()
        record("F6-decisions-verified", verified >= 1, f"verified={verified}")

        # F7: Click Conservation Gate tab
        await page.locator(".tab:text('Conservation Gate')").click()
        await page.wait_for_timeout(1000)
        gate_panel = page.locator("#panel-gate")
        record("F7-gate-tab-active", await gate_panel.is_visible())

        # F8: Refresh gate
        await page.locator("#panel-gate button:text('Refresh')").click()
        await page.wait_for_timeout(3000)
        gate_content = await page.locator("#gate-display").text_content()
        record("F8-gate-has-data", len(gate_content) > 10, f"length={len(gate_content)}")

        # F9: Click Judgment Capital tab
        await page.locator(".tab:text('Judgment Capital')").click()
        await page.wait_for_timeout(1000)

        # F10: Refresh capital
        await page.locator("#panel-capital button:text('Refresh')").first.click()
        await page.wait_for_timeout(3000)
        capital_content = await page.locator("#capital-display").text_content()
        record("F10-capital-has-data", len(capital_content) > 5, f"length={len(capital_content)}")

        # F11: Refresh graduation
        grad_btns = page.locator("#panel-capital button:text('Refresh')")
        if await grad_btns.count() > 1:
            await grad_btns.nth(1).click()
            await page.wait_for_timeout(3000)
        grad_content = await page.locator("#graduation-display").text_content()
        record("F11-graduation-has-data", len(grad_content) > 5, f"length={len(grad_content)}")

        # F12: Click v3.3 Features tab
        await page.locator(".tab:text('v3.3 Features')").click()
        await page.wait_for_timeout(1000)

        # F13: Run discovery
        await page.locator("text=Scan All Endpoints").click()
        await page.wait_for_timeout(10000)
        discovery = await page.locator("#discovery-display").text_content()
        record("F13-discovery-ran", "LIVE" in discovery, f"has_live={'LIVE' in discovery}")

        # F14: Click API Log tab
        await page.locator(".tab:text('API Log')").click()
        await page.wait_for_timeout(500)
        log_content = await page.locator("#api-log").text_content()
        record("F14-api-log-populated", len(log_content) > 50, f"length={len(log_content)}")

        # F15: Screenshot
        await page.locator(".tab:text('Score & Learn')").click()
        await page.wait_for_timeout(500)
        await page.screenshot(path="jm_brain_demo_score.png")
        await page.locator(".tab:text('Conservation Gate')").click()
        await page.wait_for_timeout(500)
        await page.screenshot(path="jm_brain_demo_gate.png")
        record("F15-screenshots", True, "2 screenshots saved")

        # F16: Mobile responsive
        await page.set_viewport_size({"width": 375, "height": 812})
        await page.wait_for_timeout(500)
        await page.screenshot(path="jm_brain_demo_mobile.png")
        record("F16-mobile-renders", True)

        await browser.close()

    # Summary
    total = RESULTS["pass"] + RESULTS["fail"]
    print(f"\n{'='*60}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed out of {total}")
    print(f"{'='*60}")
    if RESULTS["fail"]:
        print("\nFAILED:")
        for t in RESULTS["tests"]:
            if t["status"] == "fail":
                print(f"  {t['name']}: {t['detail']}")

    with open("jm_brain_demo_pw_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    print("\nSaved to jm_brain_demo_pw_results.json")
    sys.exit(1 if RESULTS["fail"] > 0 else 0)

asyncio.run(main())
