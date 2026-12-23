"""Capture the release UI using a disposable local JM tenant and an async Chromium browser."""

from __future__ import annotations

import argparse
import asyncio
from fnmatch import fnmatchcase
import json
import mimetypes
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.async_api import Page, Route, async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "experiments/je-demo"
sys.path[:0] = [str(DEMO / "tests"), str(DEMO), str(ROOT / "hosted"), str(ROOT)]
from demo_host import serve
from fixtures.common import Api
from seed_du34 import prepare


async def capture(page: Page, output: Path, label: str, only: list[str]) -> int:
    if not label.startswith("tab"):
        long_decimal = await page.evaluate(
            r"() => document.body.innerText.match(/(?<![\w.])-?\d+\.\d{5,}(?![\w.])/)?.[0]"
        )
        assert not long_decimal, f"{label}: unformatted decimal {long_decimal}"
    saved = 0
    themes: tuple[Literal["light", "dark"], ...] = ("light", "dark")
    for width in (375, 768, 1440):
        await page.set_viewport_size({"width": width, "height": 900})
        for theme in themes:
            filename = f"{label}_{width}_{theme}.jpg"
            if only and not any(fnmatchcase(filename, pattern) for pattern in only):
                continue
            await page.emulate_media(color_scheme=theme, reduced_motion="reduce")
            await page.evaluate(
                "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
            )
            await page.screenshot(
                path=output / filename,
                quality=85,
                type="jpeg",
                full_page=True,
                animations="disabled",
            )
            saved += 1
            overflow = await page.evaluate(
                "document.documentElement.scrollWidth-innerWidth"
            )
            if overflow > 1:
                print(
                    f"{label} {width} {theme}: horizontal overflow {overflow}px",
                    flush=True,
                )
    if saved:
        print(f"{label}: {saved}", flush=True)
    return saved


def seed_product(api: Api) -> str:
    cfg = dict(
        categories=["Claims"],
        actions=["Approve", "Review"],
        factors=["Exposure", "Complexity"],
        prior=[0.1, 0.1, 0.9, 0.9],
        oracle_policy="nearest",
    )
    sid, target = (
        api.call("POST", "/spaces", dict(name=name, **cfg))["id"]
        for name in ("Claims intake", "Payment review")
    )
    path = "/spaces/" + sid
    api.call(
        "POST",
        path + "/chain",
        dict(target_space_id=target, factor_mapping={"Exposure": "Exposure"}),
    )
    for i in range(28):
        row = api.call(
            "POST",
            path + "/score",
            dict(
                reference={"reference_id": f"claim-{i:03d}"},
                category="Claims",
                factors={"Exposure": 0.2 + i / 100, "Complexity": 0.55},
            ),
        )
        if i < 23:
            api.call(
                "POST",
                path + "/verify",
                dict(
                    receipt_id=row["receipt_id"],
                    executed_action=row["action"],
                    observed_at=datetime.now(timezone.utc).isoformat(),
                    evidence_id="expert",
                ),
            )
        elif i == 23:
            api.call(
                "POST",
                path + "/feedback",
                dict(
                    receipt_id=row["receipt_id"],
                    queue_review=True,
                    correct_action="Review"
                    if row["action"] == "Approve"
                    else "Approve",
                ),
            )
    return sid


async def product(page: Page, origin: str, api: Api, base: str, output: Path, only: list[str]) -> int:
    sid = await asyncio.to_thread(seed_product, api)
    base = (base or origin).rstrip("/")
    if not urlsplit(base).path.strip("/"):
        base += "/jm/brain"

    # UI can be hosted by Vite. All review and onboarding writes go to this run's loopback API.
    async def relay(route: Route) -> None:
        url = urlsplit(route.request.url)
        address = origin + url.path + ("?" + url.query if url.query else "")
        response = await route.fetch(url=address)
        await route.fulfill(response=response)

    await page.route(
        lambda url: urlsplit(url).netloc != urlsplit(origin).netloc and urlsplit(url).path.startswith("/jm/v1/"),
        relay,
    )
    await page.add_init_script(
        "localStorage.setItem('jm.brain.apiKey'," + json.dumps(api.key) + ")"
    )
    total = 0
    for label, path, ready in [
        ("dashboard", "", "Monthly usage"),
        ("space_overview", f"spaces/{sid}", "Space configuration"),
        ("space_decisions", f"spaces/{sid}#decisions", "Decisions"),
        ("space_gate", f"spaces/{sid}#gate", "Conservation gates"),
        ("space_feedback", f"spaces/{sid}#feedback", "Feedback history"),
        ("space_chains", f"spaces/{sid}#chains", "Connections"),
        ("expert", f"spaces/{sid}/expert", "Pending review queue"),
        ("settings", "settings", "Usage & billing"),
    ]:
        await page.goto(base + "/" + path, wait_until="networkidle")
        await expect(
            page.get_by_role("heading", name=ready, exact=True).first
        ).to_be_visible()
        total += await capture(page, output, label, only)
        if label == "expert":
            await page.get_by_role("button", name="Correct", exact=True).first.click()
            await expect(page.get_by_role("dialog")).to_be_visible()
            total += await capture(page, output, "expert_correction", only)
    await page.goto(base + "/onboarding", wait_until="networkidle")
    await expect(page.get_by_role("button", name="Get Started")).to_be_visible()
    total += await capture(page, output, "onboarding_welcome", only)
    await page.get_by_role("button", name="Get Started").click()
    await page.get_by_label("Space name").fill("Claims review")
    await page.get_by_role("button", name="Create Space").click()
    await expect(page.get_by_role("heading", name="Score a decision")).to_be_visible()
    total += await capture(page, output, "onboarding_score", only)
    await page.get_by_role("button", name="Score", exact=True).click()
    await page.get_by_role("button", name="Continue to verification").click()
    await page.get_by_role("button", name="Verify", exact=True).click()
    await page.get_by_role("button", name="Finish setup", exact=True).click()
    await expect(
        page.get_by_role("heading", name="Your Enterprise Brain is set up")
    ).to_be_visible()
    return total + await capture(page, output, "onboarding_complete", only)


async def demo(page: Page, origin: str, api: Api, html: Path, output: Path, only: list[str]) -> int:
    async def asset(route: Route) -> None:
        name = urlsplit(route.request.url).path.removeprefix("/capture/")
        path = (html.parent / name).resolve()
        if not path.is_relative_to(html.parent) or not path.is_file():
            await route.fulfill(status=404)
            return
        data = path.read_bytes()
        if path == html:
            data = data.replace(b"https://dlj.dakshineshwari.net", origin.encode())
        await route.fulfill(
            body=data,
            content_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
        )

    await page.route(origin + "/capture/**", asset)
    await asyncio.to_thread(prepare, api, "insurance")
    await asyncio.to_thread(prepare, api, "dispatch")
    await page.goto(origin + "/capture/" + html.name, wait_until="domcontentloaded")
    await page.locator("#api-key").fill(api.key)
    await page.get_by_role("button", name="Connect", exact=True).first.click()
    await expect(page.locator("#status-text")).to_have_text("Connected")
    tabs = [
        ("setup", "setup"),
        ("feedback", "feedback"),
        ("decision-chain", "chaining"),
        ("policy-switch", "policy"),
        ("scale-intelligence", "cohort"),
        ("expertise-transfer", "transfer"),
        ("scenarios", "scenarios"),
        ("comparison", "comparison"),
    ]
    total = 0
    for i, (tab, label) in enumerate(tabs, 1):
        await page.locator(f'[data-tab="{tab}"]').click()
        panel = page.locator("#panel-" + tab)
        await expect(panel).to_be_visible()
        if tab == "decision-chain":
            await page.locator("#du-load-chain").click()
            await expect(page.locator("#du-g-ap")).to_contain_text(
                "OPEN", timeout=180000
            )
            await page.locator("#du-create").click()
            await expect(page.locator("#du-active")).to_have_text("Chain active")
        if tab == "policy-switch":
            await page.locator("#du-load-policy").click()
            await expect(page.locator("#du-old-stats")).to_contain_text(
                "200 verified", timeout=180000
            )
        if tab in ("scale-intelligence", "expertise-transfer"):
            # The field demo automatically connects using the key entered in Setup.
            await expect(panel.locator(".body article").first).to_be_visible(
                timeout=30000
            )
        if tab == "scenarios":
            await expect(panel.locator(".pick")).to_have_count(6)
        if tab == "comparison":
            await panel.get_by_label("Demo tenant API key").fill(api.key)
            await panel.get_by_label("Speed").select_option("5")
            await panel.get_by_role("button", name="Play", exact=True).click()
            # Pause on a measured lead, since the two policies can still tie at case 35.
            await page.wait_for_function("""() => {
                const root = document.getElementById('panel-comparison');
                const count = parseInt(root.querySelector('.metrics strong')?.textContent);
                const chart = window.Chart?.getChart(root.querySelector('canvas'));
                const [jm, baseline] = chart?.data.datasets ?? [];
                return count >= 35 && jm?.data.at(-1) > baseline?.data.at(-1);
            }""", timeout=120_000)
            await panel.get_by_role("button", name="Pause", exact=True).click()
            await expect(panel.get_by_role("button", name="Next Decision")).to_be_enabled()
            await expect(panel.locator(".metrics strong").last).to_have_text(
                re.compile(r"Modeled impact · \$[1-9][0-9,]*$")
            )
            print(await panel.locator(".metrics").inner_text(), flush=True)
        total += await capture(page, output, f"tab{i}_{label}", only)
    return total


async def run(args: argparse.Namespace, origin: str, key: str) -> None:
    output = (
        ROOT / "jm-frontend/artifacts/screenshots/product"
        if args.target == "product"
        else DEMO / "artifacts/screenshots"
    )
    output.mkdir(parents=True, exist_ok=True)
    api = Api(origin, key)
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            if args.chart_js:
                await page.route(
                    "https://cdnjs.cloudflare.com/**/chart.umd.min.js",
                    lambda route: route.fulfill(
                        path=args.chart_js, content_type="text/javascript"
                    ),
                )
            if args.target == "product":
                n = await product(page, origin, api, args.base_url, output, args.only)
            else:
                n = await demo(page, origin, api, args.html.resolve(), output, args.only)
            print(f"{n} screenshots saved to {output}")
            await browser.close()
    finally:
        api.http.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("product", "demo"), required=True)
    parser.add_argument(
        "--base-url",
        default="",
        help="Product frontend origin or mounted URL. Defaults to the local built frontend.",
    )
    parser.add_argument("--only", nargs="+", default=[], help="Capture matching JPEG filenames or glob patterns.")
    parser.add_argument("--html", type=Path, default=DEMO / "brain_demo.html")
    parser.add_argument(
        "--chart-js",
        type=Path,
        default=os.getenv("DU56_CHART_JS"),
        help="Optional local copy of the pinned Chart.js CDN asset",
    )
    options = parser.parse_args()
    with serve() as (address, credential):
        asyncio.run(run(options, address, credential))
