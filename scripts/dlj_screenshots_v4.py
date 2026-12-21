"""
DLJ Product Screenshots v4 — captures key screens against Railway production
Run after Prompt 15 load test has populated production with 5 customers / 250 items.

Usage (PowerShell):
  python scripts/dlj_screenshots_v4.py

Reads DLJ_API_KEY and DLJ_BASE_URL from environment (profile).
Default base: https://dlj.dakshineshwari.net

Fixes from v3:
  - Project-scoped routes: /projects/{id}/queue, /projects/{id}/dashboard, etc.
  - Dashboard at /dashboard (not /analytics)
  - Finds project ID from dropdown, then navigates to scoped routes
"""
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright, Page

BASE = os.environ.get("DLJ_BASE_URL", "https://dlj.dakshineshwari.net")
API_KEY = os.environ.get("DLJ_API_KEY", "")
OUT = Path("dlj_screenshots")
STAMP = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")


async def shot(page: Page, name: str, wait_ms: int = 2000) -> Path:
    await page.wait_for_timeout(wait_ms)
    path = OUT / f"{STAMP}_{name}.png"
    await page.screenshot(path=str(path), full_page=True)
    print(f"  + {path}")
    return path


async def set_key_and_reload(page: Page) -> None:
    """Navigate to BASE first, then set localStorage (avoids SecurityError on about:blank)."""
    await page.goto(BASE)
    await page.wait_for_timeout(1000)
    await page.evaluate(f"localStorage.setItem('rgi-api-key', '{API_KEY}')")
    await page.reload()
    await page.wait_for_timeout(2000)


async def find_project_id(page: Page) -> str | None:
    """Find the first real project ID from the project dropdown."""
    try:
        dropdown = page.locator("select#project-chooser")
        await dropdown.wait_for(timeout=5000)
        options = await dropdown.locator("option").all()
        for opt in options:
            val = await opt.get_attribute("value")
            text = await opt.inner_text()
            if val and val != "" and "legacy" not in text.lower():
                print(f"  Found project: {text} (id: {val[:12]}...)")
                return val
    except Exception as e:
        print(f"  (could not find project: {e})")
    return None


async def main() -> None:
    base = BASE
    if "--base" in sys.argv:
        idx = sys.argv.index("--base")
        base = sys.argv[idx + 1]

    OUT.mkdir(exist_ok=True)
    print(f"Capturing DLJ screenshots to {OUT}/")
    print(f"Target: {base}\n")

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
        await page.goto(base)
        await shot(page, "01_signup")

        # 2. Authenticate and go to projects
        print("2. Authenticating...")
        await set_key_and_reload(page)
        await page.goto(f"{base}/#/projects")
        await page.wait_for_timeout(2000)

        # 3. Find project ID from dropdown
        print("3. Finding project...")
        project_id = await find_project_id(page)

        # 4. Projects list
        print("4. Projects list")
        await shot(page, "02_projects_list")

        if project_id:
            # Navigate via project-scoped routes — this sets the domain context
            prefix = f"{base}/#/projects/{project_id}"

            # 5. Scored Queue (project-scoped)
            print("5. Scored Queue")
            await page.goto(f"{prefix}/queue")
            await page.wait_for_timeout(3000)
            await shot(page, "03_scored_queue")

            # 6. Dashboard (project-scoped)
            print("6. Dashboard")
            await page.goto(f"{prefix}/dashboard")
            await page.wait_for_timeout(2500)
            await shot(page, "04_dashboard")

            # 7. Analytics (project-scoped)
            print("7. Analytics")
            await page.goto(f"{prefix}/analytics")
            await page.wait_for_timeout(2500)
            await shot(page, "05_analytics")

            # 8. Annotator Profiles (project-scoped)
            print("8. Annotator Profiles")
            await page.goto(f"{prefix}/annotators")
            await page.wait_for_timeout(2000)
            await shot(page, "06_annotator_profiles")

            # 9. Upload (project-scoped)
            print("9. Upload")
            await page.goto(f"{prefix}/upload")
            await page.wait_for_timeout(2000)
            await shot(page, "07_upload")

            # 10. Project Settings (project-scoped)
            print("10. Project Settings")
            await page.goto(f"{prefix}/settings")
            await page.wait_for_timeout(1500)
            await shot(page, "08_project_settings")
        else:
            print("  WARNING: No project found — data screens will be empty")
            await page.goto(f"{base}/#/queue")
            await page.wait_for_timeout(2500)
            await shot(page, "03_scored_queue")
            await page.goto(f"{base}/#/dashboard")
            await page.wait_for_timeout(2500)
            await shot(page, "04_dashboard")

        # 11. Label Health Report (global)
        print("11. Label Health Report")
        await page.goto(f"{base}/#/health")
        await page.wait_for_timeout(2000)
        await shot(page, "09_label_health")

        # 12. Account Settings (global)
        print("12. Settings")
        await page.goto(f"{base}/#/settings")
        await shot(page, "10_settings")

        # 13. Quickstart
        print("13. Quickstart")
        await page.goto(f"{base}/#/quickstart")
        await shot(page, "11_quickstart")

        # 14. API Docs
        print("14. API Docs")
        await page.goto(f"{base}/#/docs")
        await shot(page, "12_api_docs")

        # 15. SLA Badge
        print("15. SLA Badge")
        await page.goto(f"{base}/#/sla")
        await shot(page, "13_sla_badge")

        await ctx.close()

        # === MOBILE (390x844 @3x) ===
        print("\n=== Mobile screenshots (390x844 @3x) ===\n")
        mobile_ctx = await browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=3,
        )
        mobile = await mobile_ctx.new_page()

        # Navigate FIRST, then set localStorage (fixes SecurityError)
        await mobile.goto(base)
        await mobile.wait_for_timeout(1000)
        await mobile.evaluate(f"localStorage.setItem('rgi-api-key', '{API_KEY}')")
        await mobile.reload()
        await mobile.wait_for_timeout(2000)

        if project_id:
            prefix_m = f"{base}/#/projects/{project_id}"

            print("16. Mobile — Queue")
            await mobile.goto(f"{prefix_m}/queue")
            await mobile.wait_for_timeout(2500)
            await shot(mobile, "14_mobile_queue")

            print("17. Mobile — Dashboard")
            await mobile.goto(f"{prefix_m}/dashboard")
            await mobile.wait_for_timeout(2500)
            await shot(mobile, "15_mobile_dashboard")
        else:
            print("16. Mobile — Queue (no project)")
            await mobile.goto(f"{base}/#/queue")
            await mobile.wait_for_timeout(2000)
            await shot(mobile, "14_mobile_queue")

            print("17. Mobile — Dashboard (no project)")
            await mobile.goto(f"{base}/#/dashboard")
            await mobile.wait_for_timeout(2000)
            await shot(mobile, "15_mobile_dashboard")

        print("18. Mobile — Projects")
        await mobile.goto(f"{base}/#/projects")
        await mobile.wait_for_timeout(1500)
        await shot(mobile, "16_mobile_projects")

        await mobile_ctx.close()
        await browser.close()

    count = len(list(OUT.glob(f"{STAMP}_*.png")))
    print(f"\nDone. {count} screenshots in {OUT}/")


if __name__ == "__main__":
    asyncio.run(main())
