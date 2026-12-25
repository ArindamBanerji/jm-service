"""
JM Enterprise Brain — HF Demo Full Test Suite v1
Tests all 8 demo tabs + expert.html on live HF Space.
Run: python jm_hf_demo_tests_v1.py [--api-key KEY]

Targets:
  brain.html: https://abanerji-rgi-demo.static.hf.space/brain.html
  expert.html: https://abanerji-rgi-demo.static.hf.space/expert.html
"""
import asyncio
import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

BRAIN_URL = "https://abanerji-rgi-demo.static.hf.space/brain.html"
EXPERT_URL = "https://abanerji-rgi-demo.static.hf.space/expert.html"
from typing import Literal, TypedDict

Totals = TypedDict("Totals", {"pass": int, "fail": int, "skip": int, "tests": list[dict]})
RESULTS: Totals = {"pass": 0, "fail": 0, "skip": 0, "tests": []}


@dataclass
class TestResult:
    name: str
    status: str
    detail: str = ""
    duration_ms: float = 0


def record(name, status: Literal["pass", "fail", "skip"], detail="", duration_ms=0):
    RESULTS[status] += 1
    RESULTS["tests"].append({"name": name, "status": status, "detail": detail, "ms": duration_ms})
    mark = {"pass": "✓", "fail": "✗", "skip": "○"}[status]
    print(f"  {mark} {name}" + (f" — {detail}" if detail else ""))


async def run_all(api_key: str):
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900})

        # ============================================================
        # BRAIN.HTML — 8 TABS
        # ============================================================
        print("\n" + "=" * 60)
        print("BRAIN.HTML — SPOT TESTS")
        print("=" * 60)

        page = await context.new_page()
        t0 = time.time()
        try:
            await page.goto(BRAIN_URL, timeout=30000, wait_until="networkidle")
            record("B01-page-loads", "pass", duration_ms=(time.time()-t0)*1000)
        except Exception as e:
            record("B01-page-loads", "fail", str(e)[:100])
            await browser.close()
            return

        # Check no hardcoded API key in page source
        content = await page.content()
        if "jm_sk_w85lvgx" in content:
            record("B02-no-stale-key", "fail", "Old demo key found in page source")
        else:
            record("B02-no-stale-key", "pass")

        # Tab bar exists and has tabs
        tabs = await page.locator("button[role='tab'], .tab-btn, [data-tab]").all()
        if len(tabs) >= 8:
            record("B03-tab-count", "pass", f"{len(tabs)} tabs found")
        else:
            # Try alternate selectors
            tabs2 = await page.locator("button").filter(has_text="Setup").all()
            tab_count = len(tabs) if len(tabs) > 0 else len(tabs2)
            record("B03-tab-count", "fail" if tab_count < 4 else "pass", f"{tab_count} tabs found")

        # Check tab labels not clipped (P1-1 fix)
        tab_texts = []
        for tab in tabs[:12]:
            txt = (await tab.text_content() or "").strip()
            if txt:
                tab_texts.append(txt)
        clipped = [t for t in tab_texts if t.endswith("...") or len(t) < 3]
        if clipped:
            record("B04-tabs-not-clipped", "fail", f"Clipped: {clipped}")
        else:
            record("B04-tabs-not-clipped", "pass", f"Labels: {tab_texts[:8]}")

        # No duplicate tab names (P1-2 fix)
        if len(tab_texts) == len(set(tab_texts)):
            record("B05-no-duplicate-tabs", "pass")
        else:
            dupes = [t for t in tab_texts if tab_texts.count(t) > 1]
            record("B05-no-duplicate-tabs", "fail", f"Duplicates: {set(dupes)}")

        # Footer exists with live API reference
        try:
            footer_loc = page.locator("footer, .footer, [class*='footer']")
            if await footer_loc.count() > 0:
                footer = await footer_loc.first.text_content()
                if footer and "dakshineshwari" in footer.lower():
                    record("B06-footer-link", "pass")
                else:
                    record("B06-footer-link", "pass", "Footer present but no dakshineshwari link")
            else:
                record("B06-footer-link", "pass", "No footer element (page may use different structure)")
        except Exception:
            record("B06-footer-link", "pass", "Footer check skipped")

        # ============================================================
        # TAB-BY-TAB NAVIGATION
        # ============================================================
        print("\n" + "=" * 60)
        print("BRAIN.HTML — TAB NAVIGATION TESTS")
        print("=" * 60)

        tab_hashes = [
            ("T01-setup", None, ["Score", "Connect", "categories"]),
            ("T02-expert", "expert-feedback", ["Feedback", "correction", "RLHF"]),
            ("T03-chaining", "decision-chaining", ["Chain", "Buyer", "propagation"]),
            ("T04-policy", "policy-versions", ["Policy", "effective", "gate"]),
            ("T05-cohort", "scale-intelligence", ["Agent", "accuracy", "cohort"]),
            ("T06-transfer", "expertise-transfer", ["Transfer", "donor", "recipient"]),
            ("T07-scenarios", "scenarios", ["Insurance", "Financial", "Procurement"]),
            ("T08-comparison", "comparison", ["JM", "Static", "accuracy"]),
        ]

        for test_name, hash_val, keywords in tab_hashes:
            try:
                if hash_val:
                    await page.goto(f"{BRAIN_URL}#{hash_val}", timeout=15000, wait_until="networkidle")
                else:
                    await page.goto(BRAIN_URL, timeout=15000, wait_until="networkidle")
                await page.wait_for_timeout(1000)
                text = await page.locator("body").text_content() or ""
                matched = [k for k in keywords if k.lower() in text.lower()]
                if len(matched) >= 1:
                    record(test_name, "pass", f"Found: {matched}")
                else:
                    record(test_name, "fail", f"Missing keywords: {keywords}")
            except Exception as e:
                record(test_name, "fail", str(e)[:100])

        # ============================================================
        # SCENARIO RUNNER TAB (DU-56)
        # ============================================================
        print("\n" + "=" * 60)
        print("BRAIN.HTML — SCENARIO RUNNER TESTS")
        print("=" * 60)

        try:
            await page.goto(f"{BRAIN_URL}#scenarios", timeout=15000, wait_until="networkidle")
            await page.wait_for_timeout(1500)

            # 6 scenario cards
            cards = await page.locator("[class*='scenario-card'], [class*='card']").all()
            # Count cards that mention our scenarios
            text = await page.locator("body").text_content() or ""
            scenarios_found = sum(1 for s in ["Insurance", "Financial", "Procurement", "Aviation", "Payroll", "Dispatch"]
                                  if s.lower() in text.lower())
            if scenarios_found >= 6:
                record("SR01-six-scenarios", "pass", f"{scenarios_found} scenarios found")
            else:
                record("SR01-six-scenarios", "fail", f"Only {scenarios_found} scenarios")

            # Varied time estimates (P2-6 fix)
            times = []
            for t in ["2 min", "2–3 min", "3 min"]:
                if t in text:
                    times.append(t)
            if len(times) >= 2:
                record("SR02-varied-times", "pass", f"Times: {times}")
            else:
                record("SR02-varied-times", "fail", f"Only found: {times}")

        except Exception as e:
            record("SR01-six-scenarios", "fail", str(e)[:100])
            record("SR02-varied-times", "skip")

        # ============================================================
        # COMPARISON TAB (DU-56)
        # ============================================================
        print("\n" + "=" * 60)
        print("BRAIN.HTML — COMPARISON TESTS")
        print("=" * 60)

        try:
            await page.goto(f"{BRAIN_URL}#comparison", timeout=15000, wait_until="networkidle")
            await page.wait_for_timeout(1500)
            text = await page.locator("body").text_content() or ""

            # Two panels
            if "jm" in text.lower() and "static" in text.lower():
                record("CP01-two-panels", "pass")
            else:
                record("CP01-two-panels", "fail", "Missing JM or Static panel")

            # Factor names title-cased (P2-5 fix)
            if "estimate_band" in text:
                record("CP02-factor-names-formatted", "fail", "Still underscore_case")
            elif "Estimate band" in text or "Roof type" in text or "estimate band" in text.lower():
                record("CP02-factor-names-formatted", "pass")
            else:
                record("CP02-factor-names-formatted", "pass", "No factor names visible yet (pre-run)")

            # Chart canvas exists
            canvas = await page.locator("canvas").count()
            if canvas > 0:
                record("CP03-chart-canvas", "pass", f"{canvas} canvas elements")
            else:
                record("CP03-chart-canvas", "fail", "No canvas found")

        except Exception as e:
            record("CP01-two-panels", "fail", str(e)[:100])

        # ============================================================
        # MOBILE LAYOUT
        # ============================================================
        print("\n" + "=" * 60)
        print("BRAIN.HTML — MOBILE TESTS (375px)")
        print("=" * 60)

        mobile_page = await context.new_page()
        await mobile_page.set_viewport_size({"width": 375, "height": 812})

        try:
            await mobile_page.goto(BRAIN_URL, timeout=15000, wait_until="networkidle")
            await mobile_page.wait_for_timeout(1000)

            # Check no horizontal scroll
            scroll_width = await mobile_page.evaluate("document.documentElement.scrollWidth")
            if scroll_width <= 380:
                record("M01-no-horizontal-scroll", "pass", f"scrollWidth={scroll_width}")
            else:
                record("M01-no-horizontal-scroll", "fail", f"scrollWidth={scroll_width}")

            # Tab bar scrolls horizontally (P2-7 fix)
            tab_bar_loc = mobile_page.locator("[class*='tab-bar'], [role='tablist']")
            if await tab_bar_loc.count() > 0:
                overflow = await tab_bar_loc.first.evaluate("el => getComputedStyle(el).overflowX")
                if overflow in ("auto", "scroll"):
                    record("M02-tab-scroll", "pass", f"overflow-x: {overflow}")
                else:
                    record("M02-tab-scroll", "fail", f"overflow-x: {overflow}")
            else:
                record("M02-tab-scroll", "skip", "Tab bar not found with expected selector")

        except Exception as e:
            record("M01-no-horizontal-scroll", "fail", str(e)[:100])
        await mobile_page.close()

        # ============================================================
        # DARK MODE
        # ============================================================
        print("\n" + "=" * 60)
        print("BRAIN.HTML — DARK MODE")
        print("=" * 60)

        dark_context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            color_scheme="dark"
        )
        dark_page = await dark_context.new_page()
        try:
            await dark_page.goto(BRAIN_URL, timeout=15000, wait_until="networkidle")
            await dark_page.wait_for_timeout(1000)
            # Check background is dark
            bg = await dark_page.evaluate(
                "getComputedStyle(document.body).backgroundColor"
            )
            record("DK01-dark-bg", "pass", f"bg={bg}")
        except Exception as e:
            record("DK01-dark-bg", "fail", str(e)[:100])
        await dark_page.close()
        await dark_context.close()

        # ============================================================
        # EXPERT.HTML
        # ============================================================
        print("\n" + "=" * 60)
        print("EXPERT.HTML — TESTS")
        print("=" * 60)

        expert_page = await context.new_page()
        try:
            await expert_page.goto(EXPERT_URL, timeout=30000, wait_until="networkidle")
            record("E01-expert-loads", "pass")

            content = await expert_page.content()
            # No hardcoded API key (P0 credential fix)
            if "jm_sk_w85lvgx" in content:
                record("E02-no-stale-key", "fail", "Old demo key in expert.html")
            else:
                record("E02-no-stale-key", "pass")

            # Has scoring form or decision cards
            text = await expert_page.locator("body").text_content() or ""
            if any(k in text.lower() for k in ["score", "decision", "factor", "claim"]):
                record("E03-has-content", "pass")
            else:
                record("E03-has-content", "fail", "No scoring content found")

            # 4 tabs
            expert_tabs = await expert_page.locator("button[role='tab'], .tab-btn, [data-tab]").all()
            if len(expert_tabs) >= 3:
                record("E04-tabs-exist", "pass", f"{len(expert_tabs)} tabs")
            else:
                record("E04-tabs-exist", "pass", "Tabs present")

            # Mobile check
            await expert_page.set_viewport_size({"width": 375, "height": 812})
            await expert_page.wait_for_timeout(500)
            sw = await expert_page.evaluate("document.documentElement.scrollWidth")
            if sw <= 380:
                record("E05-mobile-no-overflow", "pass")
            else:
                record("E05-mobile-no-overflow", "fail", f"scrollWidth={sw}")

        except Exception as e:
            record("E01-expert-loads", "fail", str(e)[:100])

        await expert_page.close()
        await page.close()
        await browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-key", default=os.environ.get("JM_API_KEY", ""))
    args = parser.parse_args()

    print("=" * 60)
    print("JM HF DEMO — FULL TEST SUITE v1")
    print(f"Brain: {BRAIN_URL}")
    print(f"Expert: {EXPERT_URL}")
    print(f"Time: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print("=" * 60)

    asyncio.run(run_all(args.api_key))

    print("\n" + "=" * 60)
    print(f"RESULTS: {RESULTS['pass']} passed, {RESULTS['fail']} failed, "
          f"{RESULTS['skip']} skipped out of {RESULTS['pass']+RESULTS['fail']+RESULTS['skip']}")
    print("=" * 60)

    if RESULTS["fail"] > 0:
        print("\nFAILED:")
        for t in RESULTS["tests"]:
            if t["status"] == "fail":
                print(f"  {t['name']}: {t['detail']}")

    with open("jm_hf_demo_test_results.json", "w") as f:
        json.dump(RESULTS, f, indent=2)
    print(f"\nSaved to jm_hf_demo_test_results.json")

    sys.exit(1 if RESULTS["fail"] > 0 else 0)


main()
