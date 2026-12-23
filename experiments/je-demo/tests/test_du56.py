"""Exercise the HF walkthrough UI through real local JM HTTP routes."""
from __future__ import annotations

import json
import os
from pathlib import Path
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright

from demo_host import serve
from fixtures.common import Api

DEMO=Path(__file__).resolve().parents[1]
SOURCE=Path(os.environ.get("DU56_SOURCE",DEMO))
SHOTS=DEMO/"screenshots"/"du56"


@pytest.fixture(scope="module")
def api() -> Iterator[Api]:
    with serve() as (base,key):
        c=Api(base,key)
        yield c
        c.http.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        b=p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser: Browser,api: Api) -> Iterator[Page]:
    p=browser.new_page(viewport={"width":1120,"height":850})
    errors=[]
    p.on("pageerror",lambda e:errors.append(str(e)))
    def assets(route: Route) -> None:
        name=route.request.url.split("/demo/",1)[1].split("?")[0]
        file=SOURCE/name
        if not file.is_file():
            route.fulfill(status=404)
            return
        mime={".js":"text/javascript",".json":"application/json",".css":"text/css",".html":"text/html"}[file.suffix]
        content=file.read_bytes()
        if name=="brain_demo.html":
            content=content.replace(b"https://dlj.dakshineshwari.net",api.origin.encode())
        route.fulfill(body=content,content_type=mime+";charset=utf-8")
    p.route(api.origin+"/demo/**",assets)
    if cached:=os.getenv("DU56_CHART_JS"):
        p.route("https://cdnjs.cloudflare.com/**/chart.umd.min.js",lambda r:r.fulfill(path=cached,content_type="text/javascript"))
    yield p
    if not p.is_closed():
        p.locator('[data-tab="setup"]').click()
        for _ in range(120):
            if not api.pages("/spaces"):break
            p.wait_for_timeout(50)
        p.close()
    assert not api.pages("/spaces"),"Run left a demo space behind"
    assert not errors,errors


def enter(p: Page,api: Api,view: str) -> None:
    p.goto(api.origin+"/demo/brain_demo.html#"+view,wait_until="domcontentloaded")
    p.locator("#panel-"+view).get_by_label("Demo tenant API key").fill(api.key)


def pick(p: Page,api: Api,index: int=0) -> None:
    enter(p,api,"scenarios")
    p.locator(f'[data-pick="{index}"]').click()
    result(p)


def result(p: Page):
    expect(p.locator("#panel-scenarios pre")).to_be_visible(timeout=30000)
    return json.loads(p.locator("#panel-scenarios pre").inner_text())


def step(p: Page):
    p.get_by_role("button",name="Next",exact=True).click()
    return result(p)


def test_sr01_selector(page: Page,api: Api):
    enter(page,api,"scenarios")
    expect(page.locator(".pick")).to_have_count(6)


def test_sr02_narration(page: Page,api: Api):
    pick(page,api)
    expect(page.locator(".step")).to_contain_text("Linda needs a queue")
    expect(page.locator(".explain")).to_contain_text("What just happened")


def test_sr03_04_real_score(page: Page,api: Api):
    pick(page,api)
    with page.expect_response(lambda r:r.url.endswith("/score") and r.request.method=="POST"):
        scores=step(page)
    assert len(scores)==5 and scores[0]["reference_receipt"] and 0<scores[0]["uncertainty"]<1


def test_sr05_progress_and_previous(page: Page,api: Api):
    pick(page,api)
    step(page)
    expect(page.get_by_role("progressbar")).to_have_attribute("value","2")
    page.get_by_role("button",name="Previous").click()
    expect(page.get_by_role("progressbar")).to_have_attribute("value","1")


def test_sr06_back_cleanup(page: Page,api: Api):
    pick(page,api)
    page.get_by_role("button",name="Back to scenarios").click()
    expect(page.locator(".pick")).to_have_count(6)


def test_sr07_restart(page: Page,api: Api):
    pick(page,api)
    old=result(page)["id"]
    step(page)
    page.get_by_role("button",name="Restart",exact=True).click()
    assert result(page)["id"]!=old
    assert len(api.pages("/spaces"))==1


@pytest.mark.parametrize("view",["scenarios","comparison"])
def test_mobile_and_dark(page: Page,api: Api,view: str):
    enter(page,api,view)
    SHOTS.mkdir(parents=True,exist_ok=True)
    for width in [375,1120]:
        page.set_viewport_size({"width":width,"height":850})
        page.emulate_media(color_scheme="dark" if width==1120 else "light")
        if view=="comparison":
            if width==375:
                for i in range(12):
                    page.get_by_role("button",name="Next Decision").click()
                    expect(page.locator(".metrics")).to_contain_text(f"{i+1}/50")
            group=page.locator(".twins")
        else:group=page.locator(".cards")
        assert len(group.evaluate("e=>getComputedStyle(e).gridTemplateColumns.split(' ')"))==(1 if width==375 else 2)
        page.locator("#panel-"+view+" input[type=password]").fill("")
        p=page.locator("#panel-"+view)
        bounds=p.evaluate("e=>({y:Math.floor(e.getBoundingClientRect().top+scrollY),height:Math.ceil(e.offsetHeight)})")
        # Keep the entire width of the requested device in the artifact.
        page.screenshot(path=str(SHOTS/f"{view}-{width}.png"),full_page=True,
                        clip={"x":0,"y":bounds["y"],"width":width,"height":bounds["height"]})


def test_sr09_financial(page: Page,api: Api):
    pick(page,api,1)
    step(page); g=step(page)
    assert any(c["status"]=="OPEN" for c in g)
    step(page);old=step(page);new=step(page)
    assert old["score"]["routed_space_id"]!=new["score"]["routed_space_id"]
    assert new["score"]["tier"]=="SHADOW"


def test_sr10_chain(page: Page,api: Api):
    pick(page,api,2)
    step(page);step(page);event=step(page);invoice=step(page);trail=step(page)
    assert event["factors_written"]==invoice["propagated_factors"]
    assert len(trail["events"])==2 and "forecast_confidence" in trail["treasury_factors"]


def test_sr11_regression(page: Page,api: Api):
    pick(page,api,5)
    step(page);step(page);cohorts=step(page);drop=step(page);alerts=step(page)
    assert len(cohorts)==5 and drop["after"]<drop["before"]
    uid=next(r["group_key"] for r in cohorts if r["rep"]=="rep_003")
    assert any(a["agent_id"]==uid and a["alert_type"] in ("accuracy_drop","shadow_divergence") for a in alerts["alerts"])


def test_insurance_final(page: Page,api: Api):
    pick(page,api)
    step(page);assert step(page)[-1]["verdict"]=="OVERRIDE"
    assert all(g["status"]=="CLOSED" for g in step(page))
    assert any(g["status"]=="OPEN" for g in step(page))
    assert step(page)["applied"]
    r=step(page)
    assert r["recipient"]["ranked"]==r["donor"]["ranked"] and all(g["verified"]==0 for g in r["gate"])


def test_aviation(page: Page,api: Api):
    pick(page,api,3)
    assert all(s["recommendation"]=="board" for s in step(page))
    assert step(page)[0]["recommendation"]=="delay"
    assert step(page)["verdict"]=="OVERRIDE"
    r=step(page)
    prob=lambda s:next(a["probability"] for a in s["ranked"] if a["action"]=="rebook")
    assert prob(r["after"])>prob(r["before"])


def test_payroll(page: Page,api: Api):
    pick(page,api,4)
    assert len(step(page))==10
    assert all(s["recommendation"]=="flag" for s in step(page))
    step(page);assert len(step(page)["cohorts"])==2


def test_sr12_switch_inflight(page: Page,api: Api):
    pick(page,api)
    page.get_by_role("button",name="Next",exact=True).click()
    page.locator('[data-tab="log"]').click()
    expect(page.locator("#panel-log")).to_be_visible()


def test_retry_preserves_posted_receipts(page: Page,api: Api):
    pick(page,api)
    calls=0
    def intermittent(route: Route) -> None:
        nonlocal calls
        calls+=1
        if calls==3:route.fulfill(status=503,body="Temporary error")
        else:route.continue_()
    page.route("**/score",intermittent)
    page.get_by_role("button",name="Next",exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text("503")
    page.get_by_role("button",name="Retry",exact=True).click()
    assert len(result(page))==5 and calls==6


def test_cd01_layout(page: Page,api: Api):
    enter(page,api,"comparison")
    children=page.locator(".twins article")
    assert children.nth(1).evaluate("e=>e.offsetLeft")>children.first.evaluate("e=>e.offsetLeft")


def test_cd02_play_pause(page: Page,api: Api):
    enter(page,api,"comparison")
    page.get_by_role("button",name="Play",exact=True).click()
    expect(page.locator(".metrics")).to_contain_text("1/50")
    page.get_by_role("button",name="Pause",exact=True).click()
    page.wait_for_timeout(1100)
    expect(page.locator(".metrics")).to_contain_text("1/50")


def test_cd03_05_manual_metrics_chart(page: Page,api: Api):
    enter(page,api,"comparison")
    page.get_by_role("button",name="Next Decision").click()
    expect(page.locator(".metrics")).to_contain_text("1/50")
    assert page.locator(".chart canvas").evaluate("c=>Chart.getChart(c).data.datasets.length")==2
    expect(page.locator(".feed-result").first).to_contain_text("Observed")


def test_cd04_06_full_replay(page: Page,api: Api):
    enter(page,api,"comparison")
    page.get_by_label("Speed").select_option("5")
    page.get_by_role("button",name="Play",exact=True).click()
    expect(page.locator(".summary")).to_be_visible(timeout=60000)
    expect(page.locator(".metrics")).to_contain_text("30 verified")
    jm,base=page.locator(".total").all_text_contents()
    assert float(jm.split("%")[0])>float(base.split("%")[0])
    delta=round((float(jm.split("%")[0])-float(base.split("%")[0]))/2)*600
    expect(page.locator(".summary h3")).to_contain_text(f"${delta:,}")
    assert page.locator(".chart canvas").count()==2
    print("Final modeled comparison:",jm,base,f"impact={delta}, verified=30/50")


def test_cd07_reset_and_chart_disposal(page: Page,api: Api):
    enter(page,api,"comparison")
    page.get_by_role("button",name="Next Decision").click()
    expect(page.locator(".metrics")).to_contain_text("1/50")
    page.get_by_role("button",name="Reset",exact=True).click()
    expect(page.locator(".metrics")).to_contain_text("0/50")
    page.locator('[data-tab="scenarios"]').click()
    expect(page.locator(".pick")).to_have_count(6)
    assert page.evaluate("Object.keys(Chart.instances).length")==0


def test_existing_tab_navigation(page: Page,api: Api):
    enter(page,api,"scenarios")
    for name in page.locator(".tab").evaluate_all("els=>els.map(e=>e.dataset.tab)"):
        page.locator(f'[data-tab="{name}"]').click()
        expect(page.locator("#panel-"+name)).to_be_visible()

def test_autoplay_waits_and_stops(page: Page,api: Api):
    pick(page,api)
    page.get_by_label("Auto-play with 3s delay").check()
    expect(page.get_by_role("progressbar")).to_have_attribute("value","2",timeout=7000)
    page.get_by_label("Auto-play with 3s delay").uncheck()
    page.wait_for_timeout(3100)
    expect(page.get_by_role("progressbar")).to_have_attribute("value","2")


def test_selected_economics_and_reload_cleanup(page: Page,api: Api):
    enter(page,api,"comparison")
    page.get_by_label("Scenario",exact=True).select_option("1")
    page.get_by_role("button",name="Next Decision").click()
    expect(page.locator(".metrics")).to_contain_text("$150 per additional correct decision")
    page.reload(wait_until="domcontentloaded")
    expect(page.locator(".metrics")).to_contain_text("0/50")
    # The unload DELETE is best-effort. A credentialed re-entry reconciles any outstanding journal.
    page.get_by_label("Demo tenant API key").fill(api.key)
    page.get_by_role("button",name="Next Decision").click()
    expect(page.locator(".metrics")).to_contain_text("1/50")
    assert len(api.pages("/spaces"))==1
