"""
DLJ Product Screenshots v3 — captures key screens against Railway production
Run after Prompt 15 load test has populated production with 5 customers / 250 items.

Usage (PowerShell):
  python scripts/dlj_screenshots_v3.py

Reads DLJ_API_KEY and DLJ_BASE_URL from environment (profile).
Default base: https://dlj.dakshineshwari.net

Changes from v2:
  - Default target is Railway production (not localhost)
  - Docstring and usage updated for production workflow
"""
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright

BASE = os.environ.get("DLJ_BASE_URL", "https://dlj.dakshineshwari.net")
API_KEY = os.environ.get("DLJ_API_KEY", "")
OUT = Path("dlj_screenshots")
STAMP = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")


async def shot(page, name, wait_ms=2000):
    await page.wait_for_timeout(wait_ms)
    path = OUT / f"{STAMP}_{name}.png"
    await page.screenshot(path=str(path), full_page=True)
    print(f"  + {path}")
    return path


async def set_key_and_reload(page):
    """Navigate to BASE first, then set localStorage (avoids SecurityError on about:blank)."""
    await page.goto(BASE)
    await page.wait_for_timeout(1000)
    await page.evaluate(f"localStorage.setItem('rgi-api-key', '{API_KEY}')")
    await page.reload()
    await page.wait_for_timeout(2000)


async def select_first_project(page):
    """Click the PROJECT dropdown and select the first real project."""
    try:
        dropdown = page.locator("select").first
        options = await dropdown.locator("option").all()
        for opt in options:
            val = await opt.get_attribute("value")
            text = await opt.inner_text()
            if val and val != "" and "legacy" not in text.lower() and "select" not in text.lower():
                await dropdown.select_option(value=val)
                print(f"  Selected project: {text}")
                await page.wait_for_timeout(1500)
                return True
    except Exception as e:
        print(f"  (could not select project: {e})")
    return False


async def main():
    if "--base" in sys.argv:
        idx = sys.argv.index("--base")
        global BASE
        BASE = sys.argv[idx + 1]

    OUT.mkdir(exist_ok=True)
    print(f"Capturing DLJ screenshots to {OUT}/")
    print(f"Target: {BASE}\n")

    if not API_KEY:
        print("ERROR: DLJ_API_KEY not set.")
        print("  Set $env:DLJ_API_KEY = '<your key>' and re-run")
        return

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        # === DESKTOP (1440x900 @2x) ===
        print("=== Desktop screenshots (1440x900 @2x) ===\n")
        ctx = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=2,
        )
        page = await ctx.new_page()

        # 1. Signup / landing (unauthenticated)
        print("1. Signup page")
        await page.goto(BASE)
        await shot(page, "01_signup")

        # 2. Authenticate
        print("2. Authenticating...")
        await set_key_and_reload(page)

        # 3. Projects list (should show load-test projects)
        print("3. Projects list")
        await page.goto(f"{BASE}/#/projects")
        await page.wait_for_timeout(1500)
        await shot(page, "02_projects_list")

        # 4. Select a project with data
        print("4. Selecting first project...")
        selected = await select_first_project(page)

        # 5. Upload screen
        print("5. Upload screen")
        await page.goto(f"{BASE}/#/upload")
        await shot(page, "03_upload")

        # 6. Scored Queue (with data if project selected)
        print("6. Scored Queue")
        await page.goto(f"{BASE}/#/queue")
        await page.wait_for_timeout(2500)
        await shot(page, "04_scored_queue")

        # 7. Review screen
        print("7. Review")
        await page.goto(f"{BASE}/#/review")
        await page.wait_for_timeout(2000)
        await shot(page, "05_review")

        # 8. Dashboard / Analytics
        print("8. Dashboard")
        await page.goto(f"{BASE}/#/analytics")
        await page.wait_for_timeout(2000)
        await shot(page, "06_dashboard")

        # 9. Annotator Profiles
        print("9. Annotator Profiles")
        await page.goto(f"{BASE}/#/annotators")
        await page.wait_for_timeout(1500)
        await shot(page, "07_annotator_profiles")

        # 10. Label Health Report
        print("10. Label Health Report")
        await page.goto(f"{BASE}/#/health")
        await page.wait_for_timeout(2000)
        await shot(page, "08_label_health")

        # 11. Settings
        print("11. Settings")
        await page.goto(f"{BASE}/#/settings")
        await shot(page, "09_settings")

        # 12. Quickstart / Guide
        print("12. Quickstart")
        await page.goto(f"{BASE}/#/quickstart")
        await shot(page, "10_quickstart")

        # 13. API Docs
        print("13. API Docs")
        await page.goto(f"{BASE}/#/docs")
        await shot(page, "11_api_docs")

        # 14. SLA Badge
        print("14. SLA Badge")
        await page.goto(f"{BASE}/#/sla")
        await shot(page, "12_sla_badge")

        await ctx.close()

        # === MOBILE (390x844 @3x) ===
        print("\n=== Mobile screenshots (390x844 @3x) ===\n")
        mobile_ctx = await browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=3,
        )
        mobile = await mobile_ctx.new_page()

        # Navigate FIRST, then set localStorage (fixes SecurityError)
        await mobile.goto(BASE)
        await mobile.wait_for_timeout(1000)
        await mobile.evaluate(f"localStorage.setItem('rgi-api-key', '{API_KEY}')")
        await mobile.reload()
        await mobile.wait_for_timeout(2000)

        print("15. Mobile — Projects")
        await mobile.goto(f"{BASE}/#/projects")
        await mobile.wait_for_timeout(1500)
        await shot(mobile, "13_mobile_projects")

        print("16. Mobile — Queue")
        await mobile.goto(f"{BASE}/#/queue")
        await mobile.wait_for_timeout(2000)
        await shot(mobile, "14_mobile_queue")

        print("17. Mobile — Dashboard")
        await mobile.goto(f"{BASE}/#/analytics")
        await mobile.wait_for_timeout(2000)
        await shot(mobile, "15_mobile_dashboard")

        await mobile_ctx.close()
        await browser.close()

    count = len(list(OUT.glob(f"{STAMP}_*.png")))
    print(f"\nDone. {count} screenshots in {OUT}/")


if __name__ == "__main__":
    asyncio.run(main())
