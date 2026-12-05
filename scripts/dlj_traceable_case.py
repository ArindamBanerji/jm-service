"""Capture a traceable DLJ review case from the production UI.

The script follows one low-confidence queue item into its review screen, then
captures the matching project's autonomy and accuracy views.  It reads
``DLJ_API_KEY`` and optional ``DLJ_BASE_URL`` from the environment.

Usage (PowerShell):
    python scripts/dlj_traceable_case.py
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path
from typing import Any

from playwright.async_api import Locator, Page, async_playwright


BASE = os.environ.get("DLJ_BASE_URL", "https://dlj.dakshineshwari.net")
API_KEY = os.environ.get("DLJ_API_KEY", "")
OUT = Path("dlj_traceable_case")


async def set_key_and_reload(page: Page, base: str) -> None:
    """Navigate first so localStorage belongs to the DLJ origin."""
    await page.goto(base, wait_until="domcontentloaded")
    await page.evaluate(
        "key => localStorage.setItem('rgi-api-key', key)", API_KEY
    )
    await page.reload(wait_until="domcontentloaded")
    await page.wait_for_timeout(2_000)


async def find_project_id(page: Page) -> str | None:
    """Return the first real project ID from the project chooser."""
    try:
        dropdown = page.locator("select#project-chooser")
        await dropdown.wait_for(state="visible", timeout=10_000)
        options_seen: list[str] = []
        for option in await dropdown.locator("option").all():
            value = await option.get_attribute("value")
            text = (await option.inner_text()).strip()
            options_seen.append(f"{text} ({value or 'empty'})")
            if value and "legacy" not in text.lower():
                print(f"Project: {text} ({value})")
                return value
        print("Project chooser options: " + ", ".join(options_seen))
    except Exception as exc:
        print(f"Could not find a project: {exc}")
    return None


def percentage(text: str) -> float:
    """Convert the first percentage in UI text to a zero-to-one score."""
    match = re.search(r"(-?\d+(?:\.\d+)?)%", text)
    if match is None:
        raise ValueError(f"No percentage found in {text!r}")
    return float(match.group(1)) / 100.0


async def table_value(row: Locator, headers: list[str], heading: str) -> str:
    """Read the cell beneath a named table heading."""
    index = headers.index(heading)
    return (await row.locator("td").nth(index).inner_text()).strip()


async def capture_flagged_item(page: Page) -> dict[str, Any]:
    """Capture the lowest-confidence visible queue row with nearby context."""
    table = page.locator(".table-wrap table.table").first
    await table.wait_for(state="visible", timeout=15_000)
    rows = table.locator("tbody tr")
    await rows.first.wait_for(state="visible", timeout=15_000)

    headers = [
        (await table.locator("thead th").nth(i).inner_text()).strip().upper()
        for i in range(await table.locator("thead th").count())
    ]
    candidates: list[tuple[float, int]] = []
    for index in range(await rows.count()):
        confidence_text = await table_value(rows.nth(index), headers, "CONFIDENCE")
        candidates.append((percentage(confidence_text), index))
    confidence, target_index = min(candidates)
    target = rows.nth(target_index)

    checkbox = target.locator("input[type=checkbox]").first
    aria_label = await checkbox.get_attribute("aria-label")
    if not aria_label or not aria_label.startswith("Select "):
        raise RuntimeError("Could not identify the selected queue item")
    label_id = aria_label.removeprefix("Select ")
    category = await table_value(target, headers, "CATEGORY")
    recommendation = await table_value(target, headers, "RECOMMENDATION")

    # Keep the header and a tight three-to-four-row window around the decision.
    row_count = await rows.count()
    start = max(0, min(target_index - 1, row_count - 4))
    end = min(row_count, start + 4)
    await page.evaluate(
        """({start, end, targetIndex}) => {
          const rows = [...document.querySelectorAll('.table-wrap table.table tbody tr')];
          rows.forEach((row, index) => {
            row.style.display = index >= start && index < end ? '' : 'none';
            row.classList.toggle('queue-focused', index === targetIndex);
          });
        }""",
        {"start": start, "end": end, "targetIndex": target_index},
    )
    await page.locator(".table-wrap").first.screenshot(
        path=str(OUT / "01_flagged_item.png"), animations="disabled"
    )
    print(f"01_flagged_item.png: {label_id}, {confidence:.0%}, {category}, {recommendation}")

    href = await target.locator("a", has_text="Review").get_attribute("href")
    if not href:
        raise RuntimeError(f"Review link missing for {label_id}")
    return {
        "item_id": label_id,
        "confidence": confidence,
        "category": category,
        "recommendation": recommendation,
        "review_href": href,
    }


async def capture_factor_detail(page: Page, base: str, item: dict[str, Any]) -> None:
    """Open the selected queue item's review page and capture its detail grid."""
    href = str(item["review_href"])
    if href.startswith("#"):
        destination = f"{base}/{href}"
    elif href.startswith("/"):
        destination = f"{base}{href}"
    else:
        destination = href
    await page.goto(destination, wait_until="domcontentloaded")
    await page.wait_for_timeout(3_000)

    detail = page.locator(".page > .grid-2").first
    await detail.wait_for(state="visible", timeout=15_000)
    await detail.screenshot(
        path=str(OUT / "02_factors_detail.png"), animations="disabled"
    )

    recommendation_card = detail.locator(".stack > .card").first
    recommendation = (
        await recommendation_card.locator("h2").first.inner_text()
    ).strip()
    confidence_text = (
        await recommendation_card.locator(".confidence strong").inner_text()
    ).strip()
    factor_rows: list[str] = []
    factors = detail.locator(".factor")
    for index in range(await factors.count()):
        factor = factors.nth(index)
        name = (await factor.locator(".factor-top span").first.inner_text()).strip()
        value = (await factor.locator(".factor-top strong").first.inner_text()).strip()
        factor_rows.append(f"{name} {value}")
    print(
        "02_factors_detail.png: "
        f"{item['item_id']}, {recommendation} at {confidence_text}; "
        + ", ".join(factor_rows)
    )


async def capture_dashboard(page: Page, dashboard_url: str) -> None:
    """Capture category autonomy and, when present, the trajectory chart."""
    await page.goto(dashboard_url, wait_until="domcontentloaded")
    await page.wait_for_timeout(3_000)

    autonomy_heading = page.locator(
        "h2.section-title", has_text="Autonomy ladder"
    ).first
    await autonomy_heading.wait_for(state="visible", timeout=15_000)
    autonomy_card = autonomy_heading.locator("xpath=..").first
    await autonomy_card.screenshot(
        path=str(OUT / "03_dashboard_categories.png"), animations="disabled"
    )

    category_rows: list[str] = []
    categories = autonomy_card.locator(".stack > .card")
    for index in range(await categories.count()):
        card = categories.nth(index)
        name = (await card.locator("strong").first.inner_text()).strip()
        tier = (await card.locator(".tier").first.inner_text()).strip()
        progress = (await card.locator("p.muted").first.inner_text()).strip()
        category_rows.append(f"{name}: {tier}, {progress}")
    print("03_dashboard_categories.png: " + "; ".join(category_rows))

    trajectory_heading = page.locator(
        "h2.section-title", has_text="Compounding accuracy"
    ).first
    if await trajectory_heading.count() and await trajectory_heading.is_visible():
        trajectory_card = trajectory_heading.locator("xpath=..").first
        chart = trajectory_card.locator("svg.recharts-surface")
        if await chart.count() and await chart.is_visible():
            await trajectory_card.screenshot(
                path=str(OUT / "04_trajectory.png"), animations="disabled"
            )
            summary = (
                await trajectory_card.locator("p.muted").first.inner_text()
            ).strip()
            improvement = (
                await trajectory_card.locator("p.muted").last.inner_text()
            ).strip()
            print(f"04_trajectory.png: {summary}; {improvement}")


async def main() -> None:
    base = BASE.rstrip("/")
    if "--base" in sys.argv:
        index = sys.argv.index("--base")
        if index + 1 >= len(sys.argv):
            raise SystemExit("--base requires a URL")
        base = sys.argv[index + 1].rstrip("/")

    if not API_KEY:
        raise SystemExit("DLJ_API_KEY is not set")
    OUT.mkdir(exist_ok=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=2,
        )
        page = await context.new_page()
        try:
            await set_key_and_reload(page, base)
            await page.goto(f"{base}/#/projects", wait_until="domcontentloaded")
            await page.wait_for_timeout(2_000)
            project_id = await find_project_id(page)
            if project_id is None:
                visible_text = (await page.locator("body").inner_text()).strip()
                print(f"Current URL: {page.url}")
                safe_text = visible_text[:4_000].encode(
                    sys.stdout.encoding or "utf-8", errors="backslashreplace"
                ).decode(sys.stdout.encoding or "utf-8")
                print("Visible page text:\n" + safe_text)
                raise RuntimeError("No non-legacy DLJ project is available")

            prefix = f"{base}/#/projects/{project_id}"
            await page.goto(f"{prefix}/queue", wait_until="domcontentloaded")
            await page.wait_for_timeout(3_000)
            item = await capture_flagged_item(page)
            await capture_factor_detail(page, base, item)
            await capture_dashboard(page, f"{prefix}/dashboard")
        finally:
            await context.close()
            await browser.close()

    images = sorted(OUT.glob("*.png"))
    if len(images) < 3:
        raise RuntimeError(f"Expected at least 3 screenshots, found {len(images)}")
    print(f"Captured {len(images)} PNG screenshots in {OUT}/")


if __name__ == "__main__":
    asyncio.run(main())
