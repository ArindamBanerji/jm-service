"""
DLJ Product Screenshots — captures key screens from dlj.dakshineshwari.net
Run: python dlj_screenshots.py
Requires: pip install playwright && playwright install chromium
Output: dlj_screenshots/ directory with timestamped PNGs
"""
import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright

BASE = "https://dlj.dakshineshwari.net"
API_KEY = os.environ.get("DLJ_API_KEY", "")
OUT = Path("dlj_screenshots")
STAMP = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")


async def shot(page, name, wait_ms=1500):
    await page.wait_for_timeout(wait_ms)
    path = OUT / f"{STAMP}_{name}.png"
    await page.screenshot(path=str(path), full_page=True)
    print(f"  ✓ {path}")


async def main():
    OUT.mkdir(exist_ok=True)
    print(f"Capturing DLJ screenshots to {OUT}/\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=2,
        )
        page = await ctx.new_page()

        # 1. Landing / signup page
        print("1. Signup page")
        await page.goto(BASE)
        await shot(page, "01_signup")

        # 2. Login with API key (if available)
        if not API_KEY:
            print("\n⚠ DLJ_API_KEY not set — skipping authenticated screens")
            print("  Set $env:DLJ_API_KEY in your profile and re-run")
            await browser.close()
            return

        # Store key in localStorage and reload
        await page.evaluate(f"localStorage.setItem('rgi-api-key', '{API_KEY}')")
        await page.reload()
        await page.wait_for_timeout(2000)

        # 3. Projects list (may be empty or have projects)
        print("2. Projects list")
        await shot(page, "02_projects")

        # 4. Try to navigate to create project
        print("3. Create project form")
        create_btn = page.locator("text=Create Project, text=New Project, text=Create").first
        try:
            await create_btn.wait_for(timeout=3000)
            await create_btn.click()
            await shot(page, "03_create_project")
        except Exception:
            print("  (no create button found, skipping)")

        # 5. Navigate through main sections via hash routes
        routes = [
            ("projects", "04_projects_list"),
            ("upload", "05_upload"),
            ("queue", "06_queue"),
            ("review", "07_review"),
            ("analytics", "08_analytics"),
            ("settings", "09_settings"),
            ("guide", "10_guide"),
            ("docs", "11_api_docs"),
        ]

        for route, name in routes:
            print(f"  Trying /#/{route}")
            try:
                await page.goto(f"{BASE}/#/{route}")
                await page.wait_for_timeout(2000)
                await shot(page, name)
            except Exception as e:
                print(f"  (skipped {route}: {e})")

        # 6. Quickstart page
        print("4. Quickstart")
        try:
            await page.goto(f"{BASE}/#/quickstart")
            await shot(page, "12_quickstart")
        except Exception:
            print("  (no quickstart route)")

        # 7. SLA badge
        print("5. SLA badge")
        try:
            await page.goto(f"{BASE}/#/sla")
            await shot(page, "13_sla_badge")
        except Exception:
            print("  (no SLA route)")

        # 8. Mobile viewport
        print("6. Mobile views")
        mobile_ctx = await browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=3,
        )
        mobile = await mobile_ctx.new_page()
        await mobile.evaluate(f"localStorage.setItem('rgi-api-key', '{API_KEY}')")

        await mobile.goto(BASE)
        await mobile.wait_for_timeout(2000)
        await mobile.screenshot(path=str(OUT / f"{STAMP}_14_mobile_home.png"), full_page=True)
        print(f"  ✓ {OUT}/{STAMP}_14_mobile_home.png")

        await mobile.goto(f"{BASE}/#/projects")
        await mobile.wait_for_timeout(2000)
        await mobile.screenshot(path=str(OUT / f"{STAMP}_15_mobile_projects.png"), full_page=True)
        print(f"  ✓ {OUT}/{STAMP}_15_mobile_projects.png")

        await mobile_ctx.close()
        await browser.close()

    print(f"\nDone. {len(list(OUT.glob(f'{STAMP}_*.png')))} screenshots in {OUT}/")


if __name__ == "__main__":
    asyncio.run(main())
