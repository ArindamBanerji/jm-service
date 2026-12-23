"""Live Chromium acceptance checks for the deployed product and both hosted demos."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
import json
import re
from urllib.parse import urlsplit
import pytest
import pytest_asyncio
from playwright.async_api import Page, Route, async_playwright, expect

from tests.external.jm_external import BASE, JM, secret

PRODUCT = BASE + "/brain/"
HF = "https://abanerji-rgi-demo.static.hf.space/"
SHOTS = Path(__file__).parent / "screenshots"
TABS = [
    "setup",
    "feedback",
    "decision-chain",
    "policy-switch",
    "scale-intelligence",
    "expertise-transfer",
    "scenarios",
    "comparison",
]
expect.set_options(timeout=30000)


@dataclass
class Visit:
    page: Page
    sid: str
    errors: list[str]


def cases(prefix: str, names: str) -> list[str]:
    return [f"{prefix}{i:02}_{name}" for i, name in enumerate(names.split(), 1)]


@pytest_asyncio.fixture
async def visit(case: str) -> AsyncIterator[Visit]:
    code = case.split("_")[0]
    product = code.startswith("P")
    writes = code.startswith("DF") and code != "DF08"
    key = secret("JM_TEST_KEY_1" if writes else "JM_TEST_KEY_2")
    client = JM(key, "browser")
    origin = BASE.removesuffix("/jm")
    sid = ""
    errors: list[str] = []
    with ExitStack() as resources:
        resources.callback(client.http.close)
        if product and code not in {"PF06", "P06"}:
            sid = resources.enter_context(client.space(name="External claims desk"))
            client.score(sid)
        if writes or code == "PF06":
            before = {s["id"] for s in client.call("GET", "v1/spaces")["items"]}

            def clean() -> None:
                for space in client.call("GET", "v1/spaces")["items"]:
                    if (
                        code == "PF06"
                        and space["config"]["name"] != "External onboarding"
                    ):
                        continue
                    if space["id"] not in before:
                        client.call("DELETE", "v1/spaces/" + space["id"], status=204)

            resources.callback(clean)
        if code == "DF03":
            html = (
                Path(__file__).resolve().parents[2] / "experiments/je-demo/brain_demo.html"
            ).read_text(encoding="utf8")
            fixtures = json.JSONDecoder().raw_decode(
                html.split("const fixture = ", 1)[1]
            )[0]
            for role, config in fixtures["policy"]["spaces"].items():
                if role == "old_policy":
                    config["effective_until"] = "2027-01-01"
                resources.enter_context(client.space(**config, prior=None))
        if code == "DF04":
            for name in ("DU-34 Linda's Office", "DU-34 Priya's Office"):
                space_id = resources.enter_context(
                    client.space(name=name, categories=["inspect", "routine"])
                )
                if "Linda" in name:
                    for _ in range(50):
                        client.verify(space_id, client.score(space_id, 0.1, "inspect"))
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            mobile = code in {"P07", "PF08", "D10", "E04"}
            dark = code in {"P08", "D11", "E05"}
            context = await browser.new_context(
                viewport={"width": 375 if mobile else 1440, "height": 900},
                color_scheme="dark" if dark else "light",
                service_workers="block",
            )

            async def guard(route: Route) -> None:
                req = route.request
                headers = await req.all_headers()
                token = headers.get("x-api-key") or headers.get(
                    "authorization", ""
                ).removeprefix("Bearer ")
                url = urlsplit(req.url)
                if token and (token != key or f"{url.scheme}://{url.netloc}" != origin):
                    await route.abort()
                else:
                    await route.continue_()

            await context.route("**/*", guard)
            page = await context.new_page()
            page.set_default_timeout(30000)
            page.on("pageerror", lambda exc: errors.append(type(exc).__name__))
            target = (
                PRODUCT
                if product
                else HF
                + (
                    "expert.html"
                    if code.startswith("E") or code == "D12"
                    else "brain.html"
                )
            )
            try:
                response = await page.goto(target, wait_until="domcontentloaded")
                assert response and response.status == 200
                if product:
                    await page.get_by_label("Tenant API key").fill(key)
                    await page.get_by_role("button", name="Connect", exact=True).click()
                    await expect(
                        page.get_by_role("heading", name="Dashboard", exact=True)
                    ).to_be_visible()
                yield Visit(page, sid, errors)
            finally:
                try:
                    if not page.is_closed():
                        SHOTS.mkdir(exist_ok=True)
                        await page.screenshot(
                            path=SHOTS / (case + ".jpg"),
                            quality=80,
                            mask=[
                                page.locator("input:not([type=range]),textarea"),
                                page.get_by_text(re.compile(r"jm_sk_[\w-]{15,}")),
                            ],
                        )
                finally:
                    await context.close()
                    await browser.close()


async def tab(p: Page, name: str) -> None:
    await p.locator(f'button[data-tab="{name}"]').click()
    await expect(p.locator("#panel-" + name)).to_be_visible()


async def no_overflow(p: Page) -> None:
    assert await p.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def contrast(p: Page, selector: str) -> None:
    ratio = await p.locator(
        selector
    ).first.evaluate("""el=>{
      const lum=s=>{let a=s.match(/[.\\d]+/g).slice(0,3).map(Number).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return .2126*a[0]+.7152*a[1]+.0722*a[2]};
      let bg='rgb(255,255,255)';for(let n=el;n;n=n.parentElement){const c=getComputedStyle(n).backgroundColor;if(c!=='rgba(0, 0, 0, 0)' && c!=='transparent'){bg=c;break}}
      let a=lum(bg),b=lum(getComputedStyle(el).color);return (Math.max(a,b)+.05)/(Math.min(a,b)+.05)}""")
    assert ratio >= 4.5


async def settings(p: Page) -> None:
    await (
        p.get_by_role("navigation", name="Main navigation")
        .get_by_role("link", name="Settings")
        .click()
    )
    await expect(p.get_by_role("heading", name="Settings", exact=True)).to_be_visible()


async def detail(v: Visit) -> None:
    await v.page.locator(f'main a[href$="/spaces/{v.sid}"]').first.click()
    await expect(
        v.page.get_by_role("heading", name="External claims desk", exact=True)
    ).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    cases(
        "P",
        "sidebar dashboard theme navigation settings onboarding mobile dark breadcrumbs expert masked_key usage",
    ),
)
async def test_product_spot(case: str, visit: Visit) -> None:
    p = visit.page
    code = case.split("_")[0]
    if code == "P01":
        await expect(
            p.get_by_role("navigation", name="Main navigation")
        ).to_be_visible()
    elif code == "P02":
        await expect(p.get_by_role("region", name="Decision spaces")).to_contain_text(
            "External claims desk"
        )
    elif code == "P03":
        await p.get_by_role("button", name="Switch to dark theme").click()
        await expect(
            p.get_by_role("button", name="Switch to light theme")
        ).to_be_visible()
    elif code == "P04":
        nav = p.get_by_role("navigation", name="Main navigation")
        await nav.get_by_role("link", name="Spaces", exact=True).click()
        await expect(p).to_have_url(re.compile(r"/spaces$"))
    elif code == "P05":
        await settings(p)
    elif code == "P06":
        await p.locator('main a[href$="/onboarding"]').first.click()
        await expect(p.get_by_role("button", name="Get Started")).to_be_visible()
    elif code == "P07":
        await no_overflow(p)
    elif code == "P08":
        await expect(
            p.get_by_role("button", name="Switch to light theme")
        ).to_be_visible()
        await contrast(p, "main h1")
    elif code == "P09":
        await detail(visit)
        await expect(p.get_by_role("navigation", name="Breadcrumb")).to_contain_text(
            "External claims desk"
        )
    elif code == "P10":
        await detail(visit)
        await p.get_by_role("link", name="Expert Panel", exact=True).last.click()
        await expect(
            p.get_by_role("heading", name="Expert Panel", exact=True)
        ).to_be_visible()
    elif code == "P11":
        await settings(p)
        await expect(p.get_by_text(re.compile(r"\*{4}…"))).to_be_visible()
        assert not await p.evaluate(
            "document.body.innerText.includes(localStorage.getItem('jm.brain.apiKey'))"
        )
    else:
        await expect(p.get_by_label("Decisions used this month")).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    cases(
        "PF",
        "open_space decisions gate feedback settings_return wizard expert_queue mobile_menu",
    ),
)
async def test_product_flow(case: str, visit: Visit) -> None:
    p = visit.page
    code = case.split("_")[0]
    if code in {"PF01", "PF02", "PF03", "PF04", "PF07"}:
        await detail(visit)
        if code == "PF01":
            await expect(p).to_have_url(re.compile("/spaces/" + visit.sid + "$"))
        elif code == "PF07":
            await p.locator('main a[href$="/expert"]').click()
            await expect(
                p.get_by_role("heading", name="Pending review queue")
            ).to_be_visible()
        else:
            target = {"PF02": "decisions", "PF03": "gate", "PF04": "feedback"}[code]
            await (
                p.get_by_role("navigation", name="Space sections")
                .get_by_role("link", name=target)
                .click()
            )
            if code == "PF02":
                await expect(p.locator("main table tbody tr").first).to_be_visible()
            elif code == "PF03":
                await expect(p.locator(".gate-card").first).to_contain_text("CLOSED")
            else:
                await expect(
                    p.get_by_text("No corrections yet", exact=False).first
                ).to_be_visible()
    elif code == "PF05":
        await settings(p)
        await (
            p.get_by_role("navigation", name="Main navigation")
            .get_by_role("link", name="Dashboard", exact=True)
            .click()
        )
        await expect(
            p.get_by_role("heading", name="Dashboard", exact=True)
        ).to_be_visible()
    elif code == "PF06":
        await p.locator('main a[href$="/onboarding"]').first.click()
        await p.get_by_role("button", name="Get Started").click()
        await p.get_by_label("Space name").fill("External onboarding")
        await p.get_by_role("button", name="Create Space", exact=True).click()
        await expect(p.get_by_role("heading", name="Score a decision")).to_be_visible()
    else:
        await p.get_by_role("button", name="Open navigation").click()
        drawer = p.get_by_role("dialog", name="Workspace navigation")
        await drawer.get_by_role("link", name="Settings").click()
        await expect(drawer).not_to_be_visible()
        await expect(
            p.get_by_role("heading", name="Settings", exact=True)
        ).to_be_visible()


async def connected_brain(p: Page) -> None:
    await tab(p, "setup")
    await p.locator("#api-key").fill(secret("JM_TEST_KEY_1"))
    await p.get_by_role("button", name="Connect", exact=True).click()
    await expect(p.locator("#space-card")).to_be_visible()


async def no_embedded_key(p: Page) -> None:
    # Evaluate in the browser so assertion output cannot reveal any matched value.
    assert await p.evaluate(
        r"""async () => !/jm_sk_[\w-]{25,}/.test(await (await fetch(location.href)).text())"""
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    cases(
        "D",
        "setup score feedback chaining policy scale transfer scenarios comparison mobile dark public_source",
    ),
)
async def test_demo_spot(case: str, visit: Visit) -> None:
    p = visit.page
    code = case.split("_")[0]
    if code == "D12":
        await no_embedded_key(p)
        return
    views = [
        "setup",
        "score",
        "feedback",
        "decision-chain",
        "policy-switch",
        "scale-intelligence",
        "expertise-transfer",
        "scenarios",
        "comparison",
    ]
    if code in {"D10", "D11"}:
        await tab(p, "comparison")
        if code == "D10":
            await no_overflow(p)
            await expect(p.locator("#panel-comparison")).to_be_visible()
        else:
            await contrast(p, "h1")
            await expect(p.locator(".twins")).to_be_visible()
        return
    view = views[int(code[1:]) - 1]
    await tab(p, view)
    panel = p.locator("#panel-" + view)
    if code == "D08":
        await expect(panel.locator(".pick")).to_have_count(6)
    elif code == "D09":
        await expect(panel.locator(".twins")).to_be_visible()
        await expect(panel.locator(".total")).to_have_count(2)
    else:
        selectors = {
            "setup": "#api-key",
            "score": "#score-cat",
            "feedback": "#fb-receipt",
            "decision-chain": "#du-create",
            "policy-switch": "#du-date",
            "scale-intelligence": "input[type=password]",
            "expertise-transfer": "input[type=password]",
        }
        await expect(panel.locator(selectors[view]).first).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    cases(
        "DF",
        "score handoff date_switch transfer insurance next_step comparison_play all_tabs",
    ),
)
async def test_demo_flow(case: str, visit: Visit) -> None:
    p = visit.page
    code = case.split("_")[0]
    if code == "DF08":
        for name in TABS:
            await tab(p, name)
            panel = p.locator("#panel-" + name)
            await expect(
                panel.locator(
                    "button:visible, input:visible, h2:visible, h3:visible"
                ).first
            ).to_be_visible()
        return
    if code in {"DF01", "DF02", "DF03"}:
        await connected_brain(p)
    if code == "DF01":
        await tab(p, "score")
        await p.locator("#score-ref").fill("external-demo")
        slider = p.locator(".factor-slider").first
        await slider.focus()
        await slider.press("End")
        assert await slider.input_value() == await slider.get_attribute("max")
        await (
            p.locator("#panel-score")
            .get_by_role("button", name="Score", exact=True)
            .click()
        )
        await expect(p.locator("#score-result")).to_contain_text("Recommended")
    elif code == "DF02":
        await tab(p, "decision-chain")
        await p.locator("#du-load-chain").click()
        await expect(p.locator("#du-g-ap")).to_contain_text("OPEN", timeout=120000)
        await p.locator("#du-create").click()
        await expect(p.locator("#du-active")).to_have_text("Chain active")
        await p.locator("#du-score-buyer").click()
        await p.locator("#du-verify-buyer").click()
        await expect(p.locator("#du-edge-0")).to_have_class(re.compile("sent"))
    elif code == "DF03":
        await tab(p, "policy-switch")
        for day, name in [
            ("2026-12-31", "Prior journal"),
            ("2027-01-01", "Revised journal"),
        ]:
            await p.locator("#du-date").fill(day)
            await expect(p.locator("#du-route")).to_contain_text(name)
    elif code == "DF04":
        await tab(p, "expertise-transfer")
        box = p.locator("#panel-expertise-transfer")
        await box.get_by_label("Demo tenant API key").fill(secret("JM_TEST_KEY_1"))
        await box.get_by_role("button", name="Connect", exact=True).click()
        await box.get_by_role("button", name="Preview Transfer").click()
        await box.get_by_role("button", name="Execute Transfer").click()
        await expect(box.locator(".flow")).to_have_class(re.compile("moving"))
    elif code in {"DF05", "DF06"}:
        await tab(p, "scenarios")
        box = p.locator("#panel-scenarios")
        await box.get_by_label("Demo tenant API key").fill(secret("JM_TEST_KEY_1"))
        await box.locator('[data-pick="0"]').click()
        await expect(box.locator("pre")).to_be_visible()
        await expect(box.get_by_role("progressbar")).to_have_attribute("value", "1")
        if code == "DF06":
            await box.get_by_role("button", name="Next", exact=True).click()
            await expect(box.get_by_role("progressbar")).to_have_attribute("value", "2")
            await expect(box.locator("pre")).to_be_visible()
    else:
        await tab(p, "comparison")
        box = p.locator("#panel-comparison")
        await box.get_by_label("Demo tenant API key").fill(secret("JM_TEST_KEY_1"))
        await box.get_by_role("button", name="Play", exact=True).click()
        await expect(box.locator(".metrics")).to_contain_text(
            re.compile(r"[1-9]\d*/50")
        )
        await box.get_by_role("button", name="Pause", exact=True).click()
        await expect(box.locator(".total").first).to_contain_text("%")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", cases("E", "load source scoring mobile dark"))
async def test_expert_demo(case: str, visit: Visit) -> None:
    p = visit.page
    code = case.split("_")[0]
    if code == "E01":
        await expect(
            p.get_by_role("heading", name="Three Layers, One Brain")
        ).to_be_visible()
        assert not visit.errors
    elif code == "E02":
        await no_embedded_key(p)
    elif code == "E03":
        await expect(p.locator('[data-op="score"]').first).to_be_visible()
    elif code == "E04":
        await no_overflow(p)
    else:
        await contrast(p, "h1")
