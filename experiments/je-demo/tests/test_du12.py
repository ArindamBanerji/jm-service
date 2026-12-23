"""Exercise the HF static page against authentic local JM routes, including fixture writes."""
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect

from demo_host import serve
from tests.test_chains_pw import browser  # noqa: F401 - installed Chromium/Edge launcher

DEMO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def workspace():
    with serve() as target:
        yield target


@contextmanager
def open_demo(browser, workspace, **options):
    origin, key = workspace
    page = browser.new_page(**options)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    # Only the static resources and Railway origin change. All API requests
    # leave Chromium and run through JM's score, verify, graph and routing code.
    root = origin + "/static/"
    html = (DEMO / "brain_demo.html").read_text(encoding="utf8").replace("https://dlj.dakshineshwari.net", origin)
    page.route(root+"brain_demo.html", lambda route: route.fulfill(body=html, content_type="text/html"))
    page.route("https://cdnjs.cloudflare.com/**", lambda route: route.abort())
    try:
        page.goto(root+"brain_demo.html")
        page.locator("#api-key").fill(key)
        page.get_by_role("button", name="Connect", exact=True).click()
        expect(page.locator("#status-text")).to_have_text("Connected")
        yield page
        assert not errors
    finally:
        page.close()


def el(page, name):
    return page.locator("#du-"+name)


def tab(page, name):
    page.locator(f'button[data-tab="{name}"]').click()


def wait_idle(page, kind):
    expect(el(page, "load-"+kind)).to_be_enabled(timeout=120000)


@pytest.fixture(scope="module")
def chain_data(browser, workspace):
    with open_demo(browser, workspace) as page:
        tab(page,"decision-chain")
        el(page,"load-chain").click()
        expect(el(page,"g-ap")).to_contain_text("OPEN",timeout=120000)
        el(page,"create").click()
        expect(el(page,"active")).to_have_text("Chain active",timeout=60000)


@pytest.fixture(scope="module")
def policy_data(browser, workspace):
    with open_demo(browser, workspace) as page:
        tab(page,"policy-switch")
        el(page,"load-policy").click()
        expect(el(page,"old-stats")).to_contain_text("200 verified · 92% accuracy · OPEN",timeout=180000)
        wait_idle(page,"policy")


@pytest.fixture
def chain(browser,workspace,chain_data):
    with open_demo(browser,workspace) as page:
        tab(page,"decision-chain");expect(el(page,"active")).to_have_text("Chain active")
        wait_idle(page,"chain")
        yield page


@pytest.fixture
def policy(browser,workspace,policy_data):
    with open_demo(browser,workspace) as page:
        tab(page,"policy-switch");wait_idle(page,"policy")
        expect(el(page,"route")).to_contain_text("Revised journal")
        yield page


def handoff(page, role):
    el(page,"score-"+role).click()
    el(page,"verify-"+role).click()
    wait_idle(page,"chain")


def choose(page, date, expected):
    el(page,"date").fill(date)
    expect(el(page,"route")).to_contain_text(expected)


def capture(page, directory: Path, name: str) -> None:
    page.screenshot(path=directory / f"{name}.png", full_page=True)


def test_three_space_cards(chain):
    expect(chain.locator(".du-flow h4")).to_have_text(["Buyer","AP","Treasury"])
    expect(el(chain,"g-buyer")).to_contain_text("OPEN")


def test_edge_mappings(chain):
    expect(el(chain,"edge-0")).to_contain_text("Pack factor → Invoice match")
    expect(el(chain,"edge-1")).to_contain_text("Invoice match → Forecast confidence")


def test_history_columns(chain):
    expect(chain.locator("#panel-decision-chain th")).to_have_text(["Time","Source → target","Factors written","Status"])


def test_handoff_animation_requires_verified_event(chain):
    chain.evaluate("""() => {
      window.hops=[];
      document.querySelector('.du-flow').addEventListener('animationstart', e=>window.hops.push(e.animationName))
    }""")
    handoff(chain,"buyer")
    chain.wait_for_function("window.hops.includes('du-hop')")
    expect(el(chain,"edge-0")).to_contain_text("Invoice match = 0.85")


def test_explanations_and_catalog(chain):
    detail=chain.locator("#du-steps details").nth(1)
    detail.locator("summary").click()
    expect(detail).to_contain_text("pack factor mismatch")
    detail.get_by_role("link").click()
    expect(el(chain,"eb03")).to_have_attribute("open","")


def test_chain_mobile(chain, tmp_path):
    chain.set_viewport_size({"width":375,"height":840})
    cards=[c.bounding_box() for c in chain.locator(".du-flow article").all()]
    assert cards[0]["x"] == cards[2]["x"] and cards[0]["y"] < cards[1]["y"] < cards[2]["y"]
    assert chain.evaluate("innerWidth===document.documentElement.scrollWidth")
    capture(chain, tmp_path, "chain-375")


def test_full_cascade_uses_one_reference(chain):
    chain.locator("#du-pack").fill("82")
    handoff(chain,"buyer")
    handoff(chain,"ap")
    expect(el(chain,"result-score-ap")).to_contain_text("From Buyer: Invoice match = 0.82")
    el(chain,"score-treasury").click()
    expect(el(chain,"result-score-treasury")).to_contain_text("From AP: Forecast confidence = 0.82")
    expect(el(chain,"log")).to_contain_text("Forecast confidence = 0.82")


def test_deleted_chain_does_not_propagate(chain):
    el(chain,"delete").click()
    expect(el(chain,"active")).to_have_text("No links")
    try:
        handoff(chain,"buyer")
        expect(el(chain,"result-verify-buyer")).to_contain_text("No handoff")
        el(chain,"score-ap").click()
        expect(el(chain,"result-score-ap")).to_contain_text("No propagated factor")
    finally:
        el(chain,"create").click()
        expect(el(chain,"active")).to_have_text("Chain active")


def test_api_error_can_retry(chain):
    chain.route("**/chain/history?*",lambda route:route.abort())
    el(chain,"log-refresh").click()
    expect(el(chain,"chain-status")).to_contain_text("unreachable")
    chain.unroute("**/chain/history?*")
    el(chain,"log-refresh").click()
    expect(el(chain,"chain-status")).to_have_text("History refreshed.")


def test_history_updates_in_another_view(chain,browser,workspace):
    with open_demo(browser,workspace) as second:
        tab(second,"decision-chain");wait_idle(second,"chain")
        chain.locator("#du-pack").fill("73")
        handoff(chain,"buyer")
        expect(el(second,"log").locator("tr").first).to_contain_text("Invoice match = 0.73",timeout=15000)


def test_chain_dark(chain, tmp_path):
    chain.emulate_media(color_scheme="dark",reduced_motion="reduce")
    handoff(chain,"buyer");el(chain,"score-ap").click()
    expect(el(chain,"result-score-ap")).to_contain_text("From Buyer")
    assert chain.locator("#du-edge-0 i").evaluate("e=>getComputedStyle(e).animationName")=="none"
    capture(chain, tmp_path, "chain-dark")


def test_timeline_and_date_marker(policy):
    expect(policy.locator("#du-calendar strong")).to_have_text(["Old Policy","New Policy"])
    expect(el(policy,"calendar-note")).to_contain_text("UTC")
    today=policy.evaluate("new Date().toISOString().slice(0,10)")
    assert el(policy,"today").is_visible() == ("2026-01-01" <= today < "2028-01-01")


def test_date_input(policy):
    choose(policy,"2026-05-05","Prior journal")
    expect(el(policy,"date")).to_have_value("2026-05-05")


def test_gate_comparison(policy):
    a,b=[el.bounding_box() for el in policy.locator(".du-compare article").all()]
    assert a["x"]<b["x"] and a["y"]==b["y"]
    expect(el(policy,"old-stats")).to_contain_text("200 verified · 92% accuracy · OPEN")


def test_active_route_highlight(policy):
    choose(policy,"2026-12-30","Prior journal")
    expect(el(policy,"old-band")).to_have_class("du-current")
    choose(policy,"2027-01-02","Revised journal")
    expect(el(policy,"new-band")).to_have_class("du-current")
    expect(el(policy,"old-band")).not_to_have_class("du-current")


def test_mobile_policy_timeline(policy, tmp_path):
    policy.set_viewport_size({"width":375,"height":840})
    scroller=el(policy,"calendar").locator("..")
    assert scroller.evaluate("e=>{e.scrollLeft=150;return e.scrollLeft>0}")
    assert policy.evaluate("innerWidth===document.documentElement.scrollWidth")
    scroller.evaluate("e=>e.scrollLeft=0");capture(policy, tmp_path, "policy-375")


@pytest.mark.parametrize("day,gate,name",[("2026-12-31","OPEN","Prior journal"),("2027-01-01","CLOSED","Revised journal")])
def test_inclusive_boundary_uses_routed_score(policy,day,gate,name):
    choose(policy,day,name)
    expect(el(policy,"route")).to_contain_text(gate)
    with policy.expect_request(lambda r:r.method=="POST" and r.url.endswith("/v1/score")) as request:
        el(policy,"policy-score").click()
    assert request.value.post_data_json["as_of"]==day
    expect(el(policy,"policy-result")).to_contain_text(name)


def test_successor_earns_first_verification(policy):
    expect(el(policy,"new-stats")).to_contain_text("0 verified")
    el(policy,"policy-score").click()
    expect(el(policy,"policy-result")).to_contain_text("SHADOW")
    el(policy,"policy-verify").click()
    expect(el(policy,"policy-outcome")).to_contain_text("0 → 1 verified · CLOSED")
    expect(el(policy,"new-stats")).to_contain_text("1 verified")
    expect(el(policy,"old-stats")).to_contain_text("200 verified")


def test_unrouted_date_clears_previous_selection(policy):
    choose(policy,"2028-01-01","No live route")
    expect(el(policy,"policy-score")).to_be_disabled()
    expect(policy.locator(".du-current")).to_have_count(0)


def test_policy_dark_and_unavailable_route(policy, tmp_path):
    policy.emulate_media(color_scheme="dark")
    capture(policy, tmp_path, "policy-dark")
    policy.route("**/spaces/route?*",lambda route:route.abort())
    choose(policy,"2026-04-04","unreachable")
    expect(el(policy,"policy-score")).to_be_disabled()

def test_existing_eb03_script_mapping_is_preserved(chain,workspace):
    origin,key=workspace
    headers={"Authorization":"Bearer "+key}
    api=chain.request
    spaces={s["config"]["name"]:s["id"] for s in api.get(origin+"/jm/v1/spaces",headers=headers).json()["items"]}
    path=origin+"/jm/v1/spaces/"+spaces["EB-03 Accounts payable"]+"/chain"
    dest=spaces["EB-03 Treasury"]
    edge=next(e for e in api.get(path,headers=headers).json()["chains"] if e["target_space_id"]==dest)
    assert api.delete(path+"/"+edge["chain_id"],headers=headers).status==204
    legacy=api.post(path,headers=headers,data={"target_space_id":dest,"factor_mapping":{"match_status":"forecast_confidence"}})
    assert legacy.ok
    try:
        el(chain,"log-refresh").click()
        expect(el(chain,"edge-1")).to_contain_text("Match status → Forecast confidence")
        handoff(chain,"buyer");handoff(chain,"ap");el(chain,"score-treasury").click()
        expect(el(chain,"result-score-treasury")).to_contain_text("From AP: Forecast confidence = 0.56")
    finally:
        assert api.delete(path+"/"+legacy.json()["chain_id"],headers=headers).ok
        assert api.post(path,headers=headers,data={"target_space_id":dest,"factor_mapping":edge["factor_mapping"]}).ok


def test_reloading_policy_counts_preserves_user_evidence(policy):
    before=[el(policy,id).text_content() for id in ["old-stats","new-stats"]]
    writes=[]
    policy.on("request",lambda r: writes.append(r.url) if r.method=="POST" else None)
    el(policy,"load-policy").click()
    wait_idle(policy,"policy")
    assert not writes
    assert before==[el(policy,id).text_content() for id in ["old-stats","new-stats"]]
