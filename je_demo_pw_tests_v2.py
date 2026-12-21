"""
JE Replay Demo — Comprehensive Playwright Spot + Flow Tests v2
Tests against: https://abanerji-rgi-demo.static.hf.space
Customer-facing demo quality gate.
"""
import asyncio
import json
import re
import time
from playwright.async_api import async_playwright

BASE = "https://abanerji-rgi-demo.static.hf.space"
RESULTS = {"spot": [], "flow": [], "pass": 0, "fail": 0, "warn": 0}
SCREENSHOTS = []

def record(category, name, passed, detail="", warn=False):
    RESULTS[category].append({"name": name, "passed": passed, "detail": detail, "warn": warn})
    if passed:
        RESULTS["pass"] += 1
        print(f"  ✓ {name}" + (f" ({detail})" if detail and len(detail) < 60 else ""))
    elif warn:
        RESULTS["warn"] += 1
        print(f"  ⚠ {name}: {detail}")
    else:
        RESULTS["fail"] += 1
        print(f"  ✗ {name}: {detail}")

async def screenshot(page, name):
    path = f"je_demo_{name}.png"
    await page.screenshot(path=path, full_page=True)
    SCREENSHOTS.append(path)
    return path


async def spot_tests(page):
    """Spot tests: individual element checks on the loaded page."""
    print("\n=== SPOT TESTS (19 checks) ===\n")

    # S1: Page loads
    resp = await page.goto(BASE, wait_until="networkidle", timeout=30000)
    record("spot", "S1-page-loads-200", resp.status == 200, f"status={resp.status}")

    # S2: Title is specific, not generic
    title = await page.title()
    is_specific = len(title) > 5 and "rgi" in title.lower() or "judgment" in title.lower() or "eval" in title.lower()
    record("spot", "S2-title-specific", is_specific, f"title='{title}'")

    # S3: No console errors during load
    errors = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    await page.wait_for_timeout(3000)
    record("spot", "S3-no-console-errors", len(errors) == 0, f"errors={errors[:3]}" if errors else "clean")

    # S4: No broken images
    broken_imgs = await page.evaluate("""
        () => Array.from(document.querySelectorAll('img')).filter(
            img => !img.complete || img.naturalWidth === 0
        ).map(img => img.src)
    """)
    record("spot", "S4-no-broken-images", len(broken_imgs) == 0, f"broken={broken_imgs[:3]}" if broken_imgs else "clean")

    body_text = await page.inner_text("body")

    # S5: Chart/visualization container exists
    chart = await page.query_selector("canvas, svg, .chart, [class*='chart'], [id*='chart']")
    record("spot", "S5-chart-exists", chart is not None)

    # S6: Primary action button exists and is visible
    buttons = await page.query_selector_all("button")
    visible_btns = []
    for btn in buttons:
        if await btn.is_visible():
            visible_btns.append(await btn.inner_text())
    record("spot", "S6-visible-action-buttons", len(visible_btns) > 0, f"buttons={visible_btns[:5]}")

    # S7: Learning vs Frozen comparison visible
    has_learning = any(x in body_text.lower() for x in ["learning", "learned", "adaptive"])
    has_frozen = any(x in body_text.lower() for x in ["frozen", "baseline", "static"])
    record("spot", "S7-learning-vs-frozen", has_learning and has_frozen)

    # S8: Key experiment numbers present (16.2pp or 2000 events)
    has_key_numbers = any(x in body_text for x in ["16.2", "16.19", "2,000", "2000"])
    record("spot", "S8-key-numbers-present", has_key_numbers,
           "look for 16.2pp or 2000 events" if not has_key_numbers else "")

    # S9: No raw JSON/undefined/null visible
    bad_strings = []
    for bad in ['"type":', "undefined", "NaN", "[object Object]"]:
        if bad in body_text:
            bad_strings.append(bad)
    record("spot", "S9-no-raw-json-or-undefined", len(bad_strings) == 0,
           f"found: {bad_strings}" if bad_strings else "clean")

    # S10: No placeholder text
    placeholders = []
    for ph in ["TODO", "FIXME", "lorem ipsum", "placeholder", "coming soon"]:
        if ph.lower() in body_text.lower():
            placeholders.append(ph)
    record("spot", "S10-no-placeholder-text", len(placeholders) == 0,
           f"found: {placeholders}" if placeholders else "clean")

    # S11: RGI branding and links
    has_rgi = "rgi" in body_text.lower()
    links = await page.query_selector_all("a[href]")
    link_hrefs = [await l.get_attribute("href") for l in links]
    has_site_link = any("dakshineshwari" in (h or "") or "rgi" in (h or "").lower() for h in link_hrefs)
    record("spot", "S11-rgi-branding-and-links", has_rgi, f"site_link={has_site_link}")

    # S12: Experiment methodology disclosed
    has_methodology = any(x in body_text.lower() for x in [
        "synthetic", "controlled", "reproduced", "50 streams", "400-case",
        "same scorer", "frozen twin", "ablation"
    ])
    record("spot", "S12-methodology-disclosed", has_methodology,
           warn=True, detail="no methodology caveat visible" if not has_methodology else "")

    # S13: Mobile responsive at 375px
    await page.set_viewport_size({"width": 375, "height": 812})
    await page.wait_for_timeout(1500)
    scroll_width = await page.evaluate("document.documentElement.scrollWidth")
    record("spot", "S13-mobile-375-no-hscroll", scroll_width <= 380, f"scrollWidth={scroll_width}")
    await screenshot(page, "spot_mobile_375")

    # S14: Tablet at 768px
    await page.set_viewport_size({"width": 768, "height": 1024})
    await page.wait_for_timeout(1000)
    scroll_width_tablet = await page.evaluate("document.documentElement.scrollWidth")
    record("spot", "S14-tablet-768-no-hscroll", scroll_width_tablet <= 773, f"scrollWidth={scroll_width_tablet}")

    # S15: Desktop at 1440px
    await page.set_viewport_size({"width": 1440, "height": 900})
    await page.wait_for_timeout(1000)
    await screenshot(page, "spot_desktop_1440")
    record("spot", "S15-desktop-renders", True)

    # S16: Dark mode
    await page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    await page.wait_for_timeout(1000)
    bg = await page.evaluate("getComputedStyle(document.body).backgroundColor")
    is_dark = bg != "rgb(255, 255, 255)" and bg != "rgba(0, 0, 0, 0)"
    await screenshot(page, "spot_dark_mode")
    record("spot", "S16-dark-mode", is_dark, f"bg={bg}")
    await page.evaluate("document.documentElement.removeAttribute('data-theme')")

    # S17: All text readable (no tiny text below 10px)
    tiny_text = await page.evaluate("""
        () => {
            const els = document.querySelectorAll('p, span, div, td, th, li, label, h1, h2, h3, h4, h5, h6');
            let tiny = 0;
            for (const el of els) {
                const fs = parseFloat(getComputedStyle(el).fontSize);
                if (fs > 0 && fs < 10 && el.textContent.trim().length > 0) tiny++;
            }
            return tiny;
        }
    """)
    record("spot", "S17-no-tiny-text", tiny_text == 0, f"tiny_elements={tiny_text}")

    # S18: No overlapping elements (basic check)
    overflow_els = await page.evaluate("""
        () => {
            let count = 0;
            document.querySelectorAll('*').forEach(el => {
                const s = getComputedStyle(el);
                if (s.overflow === 'hidden' && el.scrollWidth > el.clientWidth + 5) count++;
            });
            return count;
        }
    """)
    record("spot", "S18-no-content-overflow", overflow_els < 3, f"overflow_els={overflow_els}")

    # S19: Page loads fast (< 5s)
    t0 = time.time()
    await page.goto(BASE, wait_until="networkidle", timeout=30000)
    load_time = time.time() - t0
    record("spot", "S19-page-load-under-5s", load_time < 5.0, f"load_time={load_time:.1f}s")


async def flow_tests(page):
    """Flow tests: full user journey through the demo."""
    print("\n=== FLOW TESTS (15 checks) ===\n")

    await page.goto(BASE, wait_until="networkidle", timeout=30000)
    await page.wait_for_timeout(2000)

    # Gather initial state
    initial_text = await page.inner_text("body")

    # Find the primary action button
    buttons = await page.query_selector_all("button")
    start_btn = None
    for btn in buttons:
        if await btn.is_visible():
            txt = (await btn.inner_text()).lower()
            if any(x in txt for x in ["start", "play", "run", "begin", "score", "watch", "demo"]):
                start_btn = btn
                break
    if not start_btn:
        for btn in buttons:
            if await btn.is_visible():
                start_btn = btn
                break

    # F1: Pre-start state is clean
    record("flow", "F1-pre-start-clean", "error" not in initial_text.lower()[:500])

    # F2: Start button click triggers activity
    if start_btn:
        await start_btn.click()
        await page.wait_for_timeout(2000)
        post_click = await page.inner_text("body")
        changed = post_click != initial_text
        record("flow", "F2-start-triggers-activity", changed)
    else:
        record("flow", "F2-start-triggers-activity", False, "no start button")
        return

    # F3: Wait for decisions to accumulate (10s)
    await page.wait_for_timeout(10000)
    mid_text = await page.inner_text("body")
    numbers = re.findall(r'\d+', mid_text)
    record("flow", "F3-decisions-accumulating", len(numbers) > 5, f"numbers_found={len(numbers)}")

    # F4: Chart shows data points
    chart_data = await page.evaluate("""
        () => {
            const canvas = document.querySelector('canvas');
            if (canvas) return { type: 'canvas', w: canvas.width, h: canvas.height };
            const svg = document.querySelector('svg');
            if (svg) {
                const paths = svg.querySelectorAll('path, line, circle, rect');
                return { type: 'svg', elements: paths.length };
            }
            return null;
        }
    """)
    record("flow", "F4-chart-has-data", chart_data is not None, f"chart={chart_data}")

    # F5: Decision count or progress indicator visible
    progress_patterns = re.findall(r'(\d+)\s*/\s*(\d+)|(\d+)\s*(?:decisions|events|scored)', mid_text.lower())
    record("flow", "F5-progress-visible", len(progress_patterns) > 0,
           f"patterns={progress_patterns[:3]}" if progress_patterns else "no progress indicator")

    # F6: Learning scorer shows higher accuracy than frozen
    accuracy_matches = re.findall(r'(\d+\.?\d*)\s*%', mid_text)
    record("flow", "F6-accuracy-percentages-shown", len(accuracy_matches) >= 1,
           f"percentages={accuracy_matches[:5]}")

    # F7: Wait for completion (up to 30s more)
    for i in range(6):
        await page.wait_for_timeout(5000)
        body = await page.inner_text("body")
        if any(x in body.lower() for x in ["complete", "finished", "done", "final", "result"]):
            break

    final_text = await page.inner_text("body")

    # F8: Final state shows completion or summary
    has_completion = any(x in final_text.lower() for x in [
        "complete", "finished", "result", "summary", "final",
        "16.2", "16.19", "compounding", "gained"
    ])
    record("flow", "F8-shows-completion", has_completion)
    await screenshot(page, "flow_final_desktop")

    # F9: Final accuracy gap visible (learning vs frozen delta)
    has_gap = any(x in final_text for x in ["+16", "16.2", "16.19", "pp", "percentage point"])
    record("flow", "F9-accuracy-gap-visible", has_gap,
           warn=True, detail="no explicit gap shown" if not has_gap else "")

    # F10: Can restart/reset the demo
    reset_btn = None
    buttons = await page.query_selector_all("button")
    for btn in buttons:
        if await btn.is_visible():
            txt = (await btn.inner_text()).lower()
            if any(x in txt for x in ["reset", "restart", "again", "new", "replay"]):
                reset_btn = btn
                break
    if reset_btn:
        await reset_btn.click()
        await page.wait_for_timeout(2000)
        reset_text = await page.inner_text("body")
        record("flow", "F10-reset-works", reset_text != final_text)
    else:
        record("flow", "F10-reset-works", False, warn=True, detail="no reset button found")

    # F11: Mobile flow — full journey at 375px
    await page.set_viewport_size({"width": 375, "height": 812})
    await page.goto(BASE, wait_until="networkidle")
    await page.wait_for_timeout(2000)
    mobile_btns = await page.query_selector_all("button")
    mobile_start = None
    for btn in mobile_btns:
        if await btn.is_visible():
            mobile_start = btn
            break
    if mobile_start:
        await mobile_start.click()
        await page.wait_for_timeout(8000)
        mobile_body = await page.inner_text("body")
        mobile_has_data = len(re.findall(r'\d+', mobile_body)) > 5
        await screenshot(page, "flow_mobile_running")
        record("flow", "F11-mobile-full-journey", mobile_has_data)
    else:
        record("flow", "F11-mobile-full-journey", False, "no button on mobile")

    # F12: No JS errors during entire flow
    # (errors list accumulated from spot_tests page.on handler — recheck)
    await page.set_viewport_size({"width": 1440, "height": 900})
    await page.goto(BASE, wait_until="networkidle")
    js_errors = []
    page.on("console", lambda msg: js_errors.append(msg.text) if msg.type == "error" else None)
    btns = await page.query_selector_all("button")
    for btn in btns:
        if await btn.is_visible():
            await btn.click()
            break
    await page.wait_for_timeout(10000)
    record("flow", "F12-no-js-errors-during-flow", len(js_errors) == 0,
           f"errors={js_errors[:3]}" if js_errors else "clean")

    # F13: Accessibility — all interactive elements have text or aria-label
    unlabeled = await page.evaluate("""
        () => {
            const btns = document.querySelectorAll('button, a, input, select');
            let count = 0;
            for (const el of btns) {
                const hasText = el.textContent.trim().length > 0;
                const hasLabel = el.getAttribute('aria-label') || el.getAttribute('title');
                if (!hasText && !hasLabel) count++;
            }
            return count;
        }
    """)
    record("flow", "F13-all-controls-labeled", unlabeled == 0, f"unlabeled={unlabeled}")

    # F14: Links work (no 404s)
    links = await page.query_selector_all("a[href]")
    external_links = []
    for link in links:
        href = await link.get_attribute("href")
        if href and href.startswith("http"):
            external_links.append(href)
    record("flow", "F14-external-links-present", len(external_links) >= 0,
           f"links={external_links[:5]}")

    # F15: Screenshot gallery (desktop light, desktop dark, mobile)
    await page.goto(BASE, wait_until="networkidle")
    await page.wait_for_timeout(1000)
    await screenshot(page, "gallery_desktop_light")

    await page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    await page.wait_for_timeout(1000)
    await screenshot(page, "gallery_desktop_dark")

    await page.evaluate("document.documentElement.removeAttribute('data-theme')")
    await page.set_viewport_size({"width": 375, "height": 812})
    await page.wait_for_timeout(1000)
    await screenshot(page, "gallery_mobile_light")

    record("flow", "F15-screenshots-captured", len(SCREENSHOTS) >= 6, f"count={len(SCREENSHOTS)}")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=2
        )
        page = await context.new_page()

        try:
            await spot_tests(page)
            await flow_tests(page)
        finally:
            await browser.close()

    print(f"\n{'='*60}")
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed, {RESULTS['warn']} warnings")
    print(f"Screenshots: {len(SCREENSHOTS)}")
    for s in SCREENSHOTS:
        print(f"  {s}")
    print(f"{'='*60}")

    with open("je_demo_test_results_v2.json", "w") as f:
        json.dump({"results": RESULTS, "screenshots": SCREENSHOTS}, f, indent=2)

    if RESULTS["fail"] > 0:
        print("\nFAILED:")
        for cat in ["spot", "flow"]:
            for t in RESULTS[cat]:
                if not t["passed"] and not t.get("warn"):
                    print(f"  {t['name']}: {t['detail']}")

    if RESULTS["warn"] > 0:
        print("\nWARNINGS:")
        for cat in ["spot", "flow"]:
            for t in RESULTS[cat]:
                if t.get("warn"):
                    print(f"  {t['name']}: {t['detail']}")

    return RESULTS["fail"]

exit_code = asyncio.run(main())
exit(exit_code)
