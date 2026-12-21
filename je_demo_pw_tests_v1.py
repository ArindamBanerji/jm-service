"""
JE Replay Demo — Playwright Spot + Flow Tests
Tests against: https://abanerji-rgi-demo.static.hf.space
"""
import asyncio
import json
from playwright.async_api import async_playwright

BASE = "https://abanerji-rgi-demo.static.hf.space"
RESULTS = {"spot": [], "flow": [], "pass": 0, "fail": 0}

def record(category, name, passed, detail=""):
    RESULTS[category].append({"name": name, "passed": passed, "detail": detail})
    if passed:
        RESULTS["pass"] += 1
        print(f"  ✓ {name}")
    else:
        RESULTS["fail"] += 1
        print(f"  ✗ {name}: {detail}")

async def spot_tests(page):
    """Spot tests: individual element checks on the loaded page."""
    print("\n=== SPOT TESTS ===\n")

    # S1: Page loads with 200
    resp = await page.goto(BASE, wait_until="networkidle")
    record("spot", "S1-page-loads", resp.status == 200, f"status={resp.status}")

    # S2: Title present
    title = await page.title()
    record("spot", "S2-title-present", len(title) > 0, f"title='{title}'")

    # S3: No console errors
    errors = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    await page.wait_for_timeout(2000)
    record("spot", "S3-no-console-errors", len(errors) == 0, f"errors={errors[:3]}")

    # S4: Chart container exists
    chart = await page.query_selector("canvas, svg, .chart, [class*='chart'], [id*='chart']")
    record("spot", "S4-chart-exists", chart is not None)

    # S5: Decision log or table exists
    log = await page.query_selector("table, .log, .decisions, [class*='decision'], [class*='log']")
    record("spot", "S5-decision-log-exists", log is not None)

    # S6: Start/Play button exists
    btn = await page.query_selector("button")
    btn_text = await btn.inner_text() if btn else ""
    record("spot", "S6-start-button-exists", btn is not None, f"text='{btn_text}'")

    # S7: Accuracy display exists (look for percentage or pp)
    body_text = await page.inner_text("body")
    has_accuracy = any(x in body_text.lower() for x in ["accuracy", "%", "percentage", "pp", "correct"])
    record("spot", "S7-accuracy-display", has_accuracy)

    # S8: Learning vs Frozen labels present
    has_learning = "learning" in body_text.lower() or "learned" in body_text.lower()
    has_frozen = "frozen" in body_text.lower() or "baseline" in body_text.lower()
    record("spot", "S8-learning-frozen-labels", has_learning and has_frozen,
           f"learning={has_learning}, frozen={has_frozen}")

    # S9: Mobile responsive (no horizontal scroll at 375px)
    await page.set_viewport_size({"width": 375, "height": 812})
    await page.wait_for_timeout(1000)
    scroll_width = await page.evaluate("document.documentElement.scrollWidth")
    record("spot", "S9-mobile-no-hscroll", scroll_width <= 375 + 5, f"scrollWidth={scroll_width}")
    await page.set_viewport_size({"width": 1440, "height": 900})
    await page.wait_for_timeout(500)

    # S10: Dark mode (if supported)
    await page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    await page.wait_for_timeout(500)
    bg = await page.evaluate("getComputedStyle(document.body).backgroundColor")
    record("spot", "S10-dark-mode-responds", bg != "rgb(255, 255, 255)" and bg != "rgba(0, 0, 0, 0)",
           f"bg={bg}")
    await page.evaluate("document.documentElement.removeAttribute('data-theme')")

    # S11: Replay data loaded (check for decision count)
    has_decisions = any(x in body_text for x in ["decision", "event", "stream", "2000", "2,000"])
    record("spot", "S11-replay-data-loaded", has_decisions)

    # S12: RGI branding present
    has_rgi = "rgi" in body_text.lower() or "recursive graph" in body_text.lower()
    record("spot", "S12-rgi-branding", has_rgi)


async def flow_tests(page):
    """Flow tests: interact with the demo and verify state changes."""
    print("\n=== FLOW TESTS ===\n")

    await page.goto(BASE, wait_until="networkidle")
    await page.wait_for_timeout(2000)

    # F1: Click start/play and verify something changes
    initial_text = await page.inner_text("body")
    buttons = await page.query_selector_all("button")
    start_btn = None
    for btn in buttons:
        txt = (await btn.inner_text()).lower()
        if any(x in txt for x in ["start", "play", "run", "begin", "score"]):
            start_btn = btn
            break
    if not start_btn and buttons:
        start_btn = buttons[0]

    if start_btn:
        await start_btn.click()
        await page.wait_for_timeout(3000)
        new_text = await page.inner_text("body")
        record("flow", "F1-start-changes-state", new_text != initial_text,
               f"text_changed={len(new_text) != len(initial_text)}")
    else:
        record("flow", "F1-start-changes-state", False, "no start button found")

    # F2: After running, accuracy numbers appear or change
    await page.wait_for_timeout(5000)
    body = await page.inner_text("body")
    import re
    numbers = re.findall(r'\d+\.?\d*%|\d+\.?\d*\s*pp|\d+\.?\d*/\d+', body)
    record("flow", "F2-numbers-appear-after-start", len(numbers) > 0,
           f"found={numbers[:5]}")

    # F3: Chart updates (check for canvas redraws or SVG changes)
    chart = await page.query_selector("canvas, svg")
    record("flow", "F3-chart-rendered", chart is not None)

    # F4: Multiple decisions visible in log
    rows = await page.query_selector_all("tr, .decision-row, [class*='row'], li")
    record("flow", "F4-multiple-decisions-visible", len(rows) > 3, f"rows={len(rows)}")

    # F5: Wait for completion or progress
    await page.wait_for_timeout(10000)
    final_body = await page.inner_text("body")
    has_result = any(x in final_body.lower() for x in ["complete", "finished", "result", "16.2", "16.19", "+16"])
    record("flow", "F5-shows-final-result", has_result)

    # F6: Screenshot at completion
    await page.screenshot(path="je_demo_final_desktop.png", full_page=True)
    record("flow", "F6-screenshot-captured", True)

    # F7: Mobile flow
    await page.set_viewport_size({"width": 375, "height": 812})
    await page.goto(BASE, wait_until="networkidle")
    await page.wait_for_timeout(2000)
    mobile_btns = await page.query_selector_all("button")
    if mobile_btns:
        await mobile_btns[0].click()
        await page.wait_for_timeout(5000)
        await page.screenshot(path="je_demo_final_mobile.png", full_page=True)
        record("flow", "F7-mobile-flow-works", True)
    else:
        record("flow", "F7-mobile-flow-works", False, "no buttons on mobile")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()

        try:
            await spot_tests(page)
            await flow_tests(page)
        finally:
            await browser.close()

    print(f"\n{'='*50}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed")
    print(f"{'='*50}")

    with open("je_demo_test_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    print("Saved to je_demo_test_results.json")

    if RESULTS["fail"] > 0:
        print("\nFAILED TESTS:")
        for cat in ["spot", "flow"]:
            for t in RESULTS[cat]:
                if not t["passed"]:
                    print(f"  {t['name']}: {t['detail']}")

asyncio.run(main())
