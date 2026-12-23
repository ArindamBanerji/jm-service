"""Browser flows over real local JM routes and the published static landing markup."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

from demo_host import serve
from fixtures.common import Api, fixture
from seed_du34 import prepare

DEMO = Path(__file__).resolve().parents[1]
CAPTURES = DEMO / "scenario_screenshots" / "du34"


@pytest.fixture(scope="module")
def backend() -> Iterator[Api]:
    with serve() as (url, key):
        client = Api(url, key)
        try:
            prepare(client, "insurance")
            prepare(client, "dispatch")
            prepare(client, "dispatch", "01")
            yield client
        finally:
            client.http.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    page = browser.new_page(viewport={"width": 1100, "height": 850})
    page.set_default_timeout(15000)
    yield page
    page.close()


def connect(page: Page, client: Api, view: str) -> Locator:
    page.goto(client.origin + "/du34/brain_landing_v8.html#" + view, wait_until="domcontentloaded")
    box = page.locator(f'jm-field-demo[view="{view}"]')
    box.get_by_label("Demo tenant API key").fill(client.key)
    box.get_by_role("button", name="Connect", exact=True).click()
    expect(box.locator(".body article").first).to_be_visible()
    return box


@pytest.fixture
def scale(page: Page, backend: Api) -> Locator:
    return connect(page, backend, "scale-intelligence")


@pytest.fixture
def offices(page: Page, backend: Api) -> Locator:
    # Use the same trained donor with a new, empty recipient in each flow.
    config = fixture("eb01")["spaces"]["recipient"]
    config["name"] = "DU-34 Priya's Office"
    config.pop("effective_from")
    config.pop("effective_until")
    for space in backend.pages("/spaces"):
        if space["config"]["name"] == config["name"]:
            backend.call("DELETE", "/spaces/" + space["id"])
    backend.call("POST", "/spaces", config)
    return connect(page, backend, "expertise-transfer")


def batch(box: Locator, op: str) -> None:
    box.locator(f'[data-op="{op}"]').click()
    expect(box.get_by_role("status").first).to_contain_text("20 decisions scored", timeout=60000)


def apply(box: Locator) -> None:
    box.get_by_role("button", name="Preview Transfer").click()
    box.get_by_role("button", name="Execute Transfer").click()
    expect(box.get_by_text("9 inherited centroids")).to_be_visible()


def test_bars(scale: Locator) -> None:
    expect(scale.locator(".bar")).to_have_count(5)
    expect(scale.get_by_role("button", name="rep_003, 70%, active alert")).to_be_visible()


def test_bar_has_non_color_cue(scale: Locator) -> None:
    bar = scale.locator(".bar.danger")
    expect(bar).to_contain_text("⚠")
    assert "gradient" in bar.locator(".fill").evaluate("e => getComputedStyle(e).backgroundImage")


def test_aggregate(scale: Locator) -> None:
    expect(scale.get_by_label("Aggregate accuracy 85.6%")).to_be_visible()
    assert 22 < scale.locator(".average").evaluate("e => e.offsetTop") < 25


def test_alert_panel(scale: Locator) -> None:
    expect(scale.locator(".alert")).to_contain_text("accuracy_drop: 90% → 70% (-20pp)")


def test_detail(scale: Locator) -> None:
    scale.get_by_role("button", name="rep_001,", exact=False).click()
    d = scale.get_by_role("dialog")
    expect(d).to_contain_text("200 decisions · 200 verified")
    expect(d.get_by_role("cell", name="activation")).to_be_visible()
    d.get_by_role("button", name="Close").click()
    expect(d).not_to_be_visible()


def test_timeline(scale: Locator) -> None:
    scale.locator(".bar.danger").click()
    windows = scale.locator(".window")
    expect(windows).to_have_count(10)
    expect(windows.first).to_contain_text("90%")
    expect(windows.last).to_contain_text("70%")


def test_alert_focus(scale: Locator) -> None:
    scale.locator(".alert").click()
    expect(scale.locator(".selected")).to_be_focused()
    expect(scale.locator(".selected")).to_contain_text("rep_003")


def test_mobile_dispatch(page: Page, scale: Locator) -> None:
    page.set_viewport_size({"width":375,"height":812})
    assert scale.locator(".chart-scroll").evaluate("e=>e.scrollWidth > e.clientWidth")
    scale.locator(".bar.danger").click()
    expect(scale.get_by_role("dialog")).to_be_visible()
    assert scale.get_by_role("dialog").evaluate("e=>e.offsetWidth") == 375


def test_simulation_real_alert_cycle_and_reset(scale: Locator, backend: Api) -> None:
    bar = scale.locator(".bar").filter(has_text="rep_003")
    for _ in range(3):
        batch(scale, "recover")
    expect(scale.locator(".alerts")).to_contain_text("No active alerts")
    batch(scale, "degrade")
    expect(scale.locator(".alert")).to_contain_text("accuracy_drop")
    expect(bar).to_contain_text("72.2%")
    for _ in range(4):
        batch(scale, "recover")
    expect(scale.locator(".alerts")).to_contain_text("No active alerts")
    expect(bar).to_contain_text("80.8%")
    scale.locator('[data-op="reset"]').click()
    expect(bar).to_contain_text("70%")
    expect(scale.locator(".alert")).to_contain_text("90% → 70%")
    sid = next(s["id"] for s in backend.pages("/spaces") if s["config"]["name"] == "DU-34 Dispatch 01")
    group = backend.call("GET", f"/spaces/{sid}/cohorts?group_by=tag")["cohorts"]
    assert next(g for g in group if g["group_key"] == "du34-simulation")["verified_count"] == 160


def test_readiness(offices: Locator) -> None:
    donor = offices.locator(".offices article").first
    expect(donor).to_contain_text("200 verified · 92% accuracy")
    expect(donor).to_contain_text("OPEN")
    expect(donor).to_contain_text("Ready to transfer")
    assert donor.locator("progress").evaluate("e=>e.position") == 1


def test_empty_recipient(offices: Locator) -> None:
    expect(offices.get_by_text("Empty workspace")).to_be_visible()
    expect(offices.locator(".offices article").last).to_contain_text("0/50 verified")


def test_preview(offices: Locator) -> None:
    offices.get_by_role("button", name="Preview Transfer").click()
    expect(offices.get_by_text("9 centroids · 6 factors")).to_be_visible()
    expect(offices.get_by_text("~35 decisions", exact=False)).to_be_visible()


def test_execute_button(offices: Locator) -> None:
    action = offices.get_by_role("button", name="Execute Transfer")
    expect(action).to_be_disabled()
    assert action.evaluate("e=>e.classList.contains('primary')")


def test_history_table(offices: Locator) -> None:
    expect(offices.get_by_role("columnheader", name="Target gate")).to_be_visible()


def test_full_transfer_flow(offices: Locator) -> None:
    apply(offices)
    assert offices.locator(".flow").evaluate("e=>getComputedStyle(e).pointerEvents") == "none"
    assert offices.locator(".flow i").first.evaluate("e=>getComputedStyle(e).animationName") == "travel"
    offices.get_by_role("button",name="Score a claim as Priya").click()
    expect(offices.get_by_role("slider")).to_have_count(6)
    offices.get_by_role("slider").first.fill("85")
    offices.get_by_role("button",name="Score",exact=True).click()
    expect(offices.locator(".result")).to_contain_text("SHADOW")
    offices.get_by_role("button",name="Verify",exact=True).click()
    target = offices.locator(".offices article").last
    expect(target).to_contain_text("1/50 verified · 49 more needed")
    expect(target).to_contain_text("CLOSED")


def test_inherited_recommendation(offices: Locator, backend: Api) -> None:
    apply(offices)
    offices.get_by_role("button",name="Score a claim as Priya").click()
    offices.get_by_role("button",name="Score",exact=True).click()
    ids = {s["config"]["name"]:s["id"] for s in backend.pages("/spaces")}
    factors = {f:.5 for f in fixture("eb01")["spaces"]["donor"]["factors"]}
    trained = backend.call("POST","/spaces/"+ids["DU-34 Linda's Office"]+"/score",
                           {"category":"inspect","factors":factors,"reference":{"reference_id":"du34-parity"}})
    expect(offices.locator(".result")).to_contain_text("Recommendation · "+trained["action"])
    expect(offices.get_by_text("patterns transferred from Linda's 200",exact=False)).to_be_visible()


def test_updated_history(offices: Locator) -> None:
    apply(offices)
    row = offices.get_by_role("row").filter(has_text="Priya's Office")
    expect(row).to_contain_text("9")
    expect(row).to_contain_text("CLOSED")


def test_mobile_offices(page: Page, offices: Locator) -> None:
    page.set_viewport_size({"width":375,"height":812})
    cards = offices.locator(".offices article")
    assert cards.last.evaluate("e=>e.offsetTop") >= cards.first.evaluate("e=>e.offsetTop+e.offsetHeight")


def test_unready_and_errors(page: Page) -> None:
    with serve() as target:
        other = Api(*target)
        try:
            for cfg in fixture("eb01")["spaces"].values():
                cfg["name"] = "DU-34 "+cfg["name"]
                other.call("POST","/spaces",cfg)
            box = connect(page, other, "expertise-transfer")
            box.get_by_role("button",name="Preview Transfer").click()
            expect(box.get_by_text("Donor is not ready to transfer")).to_be_visible()
            expect(box.get_by_role("button",name="Execute Transfer")).to_be_disabled()
            box.get_by_label("Demo tenant API key").fill("invalid")
            box.get_by_role("button",name="Connect",exact=True).click()
            expect(box.get_by_role("status").first).to_contain_text("401")
            expect(box.locator(".offices")).to_have_count(0)
        finally:
            other.http.close()


@pytest.mark.parametrize("view", ["scale-intelligence","expertise-transfer"])
def test_screenshots(page: Page, backend: Api, view: str) -> None:
    if view == "expertise-transfer":
        prepare(backend, "insurance")
    box = connect(page, backend, view)
    if view == "expertise-transfer":
        apply(box)
        box.get_by_role("button",name="Score a claim as Priya").click()
        box.get_by_role("button",name="Preview Transfer").click()
        expect(box.get_by_text("9 centroids · 6 factors")).to_be_visible()
    CAPTURES.mkdir(parents=True,exist_ok=True)
    for width in (375,1100):
        scheme = "light" if width == 375 else "dark"
        page.set_viewport_size({"width":width,"height":850})
        page.emulate_media(color_scheme="light" if width == 375 else "dark",reduced_motion="reduce")
        assert box.evaluate("e=>e.getBoundingClientRect().width") <= width
        bounds = box.evaluate("e=>({y:Math.floor(e.getBoundingClientRect().top+scrollY),height:Math.ceil(e.getBoundingClientRect().height)})")
        page.screenshot(path=str(CAPTURES/f"{view}-{width}-{scheme}.png"),animations="disabled",
                        clip={"x":0,"y":bounds["y"],"width":width,"height":bounds["height"]},full_page=True)


def test_hf_tabs_and_key_reuse(page: Page, backend: Api) -> None:
    page.route("https://cdnjs.cloudflare.com/**", lambda route: route.abort())
    page.goto(backend.origin + "/du34/brain_demo.html", wait_until="domcontentloaded")
    page.set_viewport_size({"width": 1440, "height": 900})
    tabs = page.locator("#tabs .tab")
    names = tabs.all_text_contents()
    assert len(names) == len(set(names))
    assert {"Chain Demo", "Decision Chaining"} <= set(names)
    assert tabs.evaluate_all("""tabs => tabs.every(tab => {
        const r = tab.getBoundingClientRect(), bar = tab.parentElement.getBoundingClientRect();
        return r.left >= bar.left && r.right <= bar.right && tab.scrollWidth <= tab.clientWidth;
    })""")
    page.get_by_role("button", name="Cohort", exact=True).click()
    box = page.locator('jm-field-demo[view="scale-intelligence"]')
    expect(box.locator("form")).to_have_attribute("novalidate", "")
    box.get_by_role("button", name="Connect", exact=True).click()
    expect(box.locator(".notice")).to_have_text("Enter a demo tenant API key to connect.")
    box.get_by_label("Demo tenant API key").fill(backend.key)
    box.get_by_role("button", name="Connect", exact=True).click()
    expect(box.locator(".bar")).to_have_count(5)
    page.get_by_role("button", name="Transfer", exact=True).click()
    target = page.locator('jm-field-demo[view="expertise-transfer"]')
    expect(target.get_by_text("Ready to transfer")).to_be_visible()
