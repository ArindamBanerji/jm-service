"""Browser tests against local JM endpoints. Only the production origin is substituted."""
from pathlib import Path
import socket
from threading import Thread
from time import monotonic, sleep

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
import httpx
from playwright.sync_api import Error, expect, sync_playwright
import pytest
import uvicorn

from jm_hosted.main import create_app
from tests.test_chains import Workflow

DEMO = Path(__file__).resolve().parents[2] / "experiments/je-demo/brain_demo.html"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        try:
            instance = pw.chromium.launch()
        except Error:
            instance = pw.chromium.launch(channel="msedge")
        yield instance
        instance.close()


@pytest.fixture
def live(api_environment, monkeypatch):
    monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)
    jm = create_app(in_memory=True)
    jm.state.fixture_plans = {"tenant-a": "pro"}
    host = FastAPI()
    host.mount("/jm", jm)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        page = DEMO.read_text(encoding="utf8").replace("https://dlj.dakshineshwari.net", origin)

        @host.get("/brain_demo.html", response_class=HTMLResponse)
        def demo():
            return page

        server = uvicorn.Server(uvicorn.Config(host, log_level="error", access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started:
                assert thread.is_alive() and monotonic() < deadline, "Local JM server did not start"
                sleep(.01)
            with httpx.Client(base_url=origin + "/jm/", trust_env=False) as client:
                flow = Workflow(client, {"Authorization": "Bearer demo-owner-a"})
                yield origin, flow
        finally:
            server.should_exit = True
            thread.join(10)


class Demo:
    def __init__(self, page, flow):
        self.page = page
        self.flow = flow

    def el(self, name):
        return self.page.locator("#chain-" + name)

    def select(self, source, target):
        self.el("source").select_option(source)
        expect(self.el("source")).to_be_enabled()
        self.el("target").select_option(target)

    def link(self, field):
        self.el("mapping").get_by_label("Source field").select_option(field)
        self.el("create").click()
        expect(self.el("status")).to_have_text("Chain created.")

    def issue(self):
        self.el("score").click()
        expect(self.el("event")).to_contain_text("Source recommended")

    def verify(self):
        # The fixture's reviewed outcome agrees with the source recommendation.
        action = self.el("event").inner_text().split("Source recommended ")[1].split(".")[0]
        self.el("action").select_option(action)
        self.el("verify").click()
        expect(self.el("event")).to_contain_text("Gate ")


@pytest.fixture
def ui(browser, live):
    origin, flow = live
    page = browser.new_page()
    page.set_default_timeout(5000)
    page.route("https://cdnjs.cloudflare.com/**", lambda route: route.abort())
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(origin + "/brain_demo.html")
        page.locator("#api-key").fill("demo-owner-a")
        page.get_by_role("button", name="Connect", exact=True).click()
        expect(page.locator("#status-text")).to_have_text("Connected")
        page.locator('button[data-tab="chaining"]').click()
        demo = Demo(page, flow)
        expect(demo.el("source").locator("option")).to_have_count(3)
        demo.select(flow.a, flow.b)
        yield demo
        assert not errors
    finally:
        page.close()


@pytest.mark.parametrize("element", ["source","target","add","create","refresh","ref","value","score","verify","after"])
def test_controls_render(ui, element):
    expect(ui.el(element)).to_be_visible()


def test_correct_factor_domains(ui):
    source = ui.el("mapping").get_by_label("Source field")
    target = ui.el("mapping").get_by_label("Target factor")
    assert source.locator("option").all_text_contents() == [
        "Verified recommendation (1 or 0)", "Signed outcome quality", "Verified action · accept",
        "Verified action · review", "Pack (issued factor)"]
    assert target.locator("option").all_text_contents() == ["Invoice"]
    assert ui.flow.a not in ui.el("target").locator("option").evaluate_all("opts => opts.map(o=>o.value)")


def test_arrow_and_mapping_edits(ui):
    expect(ui.el("arrow")).to_contain_text("Buyer → AP")
    ui.el("mapping").get_by_label("Source field").select_option("factor:pack")
    expect(ui.el("arrow")).to_contain_text("Factor:pack → Invoice")
    ui.el("add").click()
    expect(ui.el("mapping").get_by_label("Target factor")).to_have_count(2)
    ui.el("mapping").get_by_text("Remove mapping").last.click()
    expect(ui.el("mapping").get_by_label("Target factor")).to_have_count(1)


@pytest.mark.parametrize("width", [375, 768, 1440])
def test_layout(ui, width):
    ui.page.set_viewport_size({"width": width, "height":800})
    assert ui.page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width == 375:
        assert ui.el("source").bounding_box()["y"] < ui.el("target").bounding_box()["y"]


def test_dark_appearance(ui):
    ui.page.emulate_media(color_scheme="dark")
    for element in ["source", "target", "create", "monitor", "arrow"]:
        loc = ui.el(element)
        expect(loc).to_be_visible()
        assert loc.evaluate("e=>getComputedStyle(e).color !== getComputedStyle(document.body).backgroundColor")


def test_create_and_delete(ui):
    expect(ui.el("create")).to_be_enabled()
    ui.link("confirmed")
    expect(ui.el("monitor")).to_contain_text("AP · 0 propagated · Idle")
    ui.el("monitor").get_by_role("button", name="Delete chain to AP").click()
    expect(ui.el("monitor")).to_have_text("No outgoing chains.")
    expect(ui.el("score")).to_be_disabled()


def test_invalid_mapping(ui):
    ui.el("add").click()
    ui.el("create").click()
    expect(ui.el("status")).to_contain_text("use each field once")
    assert ui.flow.monitor() == []


def test_server_validation(ui):
    ui.link("confirmed")
    ui.el("create").click()
    expect(ui.el("status")).to_have_text("Chain already exists")


def test_full_handoff(ui):
    ui.flow.warm()
    ui.link("factor:pack")
    ui.issue()
    expect(ui.el("verify")).to_be_disabled()
    ui.verify()
    expect(ui.el("event")).to_contain_text("Propagated to AP")
    expect(ui.el("monitor")).to_contain_text("1 propagated · Recent")
    ui.el("after").click()
    expect(ui.el("diff")).to_contain_text("Invoice · Before 0.1 → After 0.85 (propagated)")
    assert ui.flow.events()[0]["status"] == "success"


def test_three_stage(ui):
    ui.flow.warm()
    ui.flow.warm(ui.flow.b)
    ui.link("factor:pack")
    ui.select(ui.flow.b, ui.flow.c)
    ui.link("factor:invoice")
    ui.select(ui.flow.a, ui.flow.b)
    ui.issue()
    ui.verify()
    assert ui.flow.events(ui.flow.b) == []
    ui.select(ui.flow.b, ui.flow.c)
    ui.el("value").fill("0.2")
    ui.issue()
    ui.verify()
    ui.el("after").click()
    expect(ui.el("diff")).to_contain_text("Due · Before 0.1 → After 0.85 (propagated)")


def test_deleted_midflight(ui):
    ui.flow.warm()
    ui.link("confirmed")
    ui.issue()
    chain, = ui.flow.monitor()
    assert ui.flow.call("DELETE", f'/{ui.flow.a}/chain/{chain["chain_id"]}').status_code == 204
    ui.verify()
    expect(ui.el("event")).to_contain_text("Gate OPEN")
    expect(ui.el("event")).to_contain_text("No propagation.")
    ui.el("after").click()
    expect(ui.el("diff")).to_contain_text("After 0.1 (supplied)")


def test_closed_source(ui):
    ui.link("confirmed")
    ui.issue()
    ui.verify()
    expect(ui.el("event")).to_contain_text("Gate CLOSED")
    expect(ui.el("monitor")).to_contain_text("0 propagated")


def test_missing_measured_outcome(ui):
    ui.flow.warm()
    ui.link("outcome_quality")
    ui.issue()
    ui.verify()
    expect(ui.el("event")).to_contain_text("AP: Mapped outcome field unavailable")
    assert ui.flow.events()[0]["status"] == "failed"


def test_refresh_reads_external_changes(ui):
    assert ui.flow.chain().status_code == 201
    ui.el("refresh").click()
    expect(ui.el("monitor")).to_contain_text("Never propagated")
    ui.el("score").click()
    expect(ui.el("event")).to_contain_text("Source recommended")


def test_case_change_invalidates_receipt(ui):
    ui.link("confirmed")
    ui.issue()
    ui.el("ref").fill("another-order")
    expect(ui.el("event")).to_be_empty()
    expect(ui.el("verify")).to_be_disabled()
