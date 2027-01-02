"""Exercise the production Brain bundle with an isolated workspace per browser context."""
import subprocess
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import pytest
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright

FRONTEND = Path(__file__).resolve().parents[1]
BASE = "https://workspace.test/jm/brain/"
SPACE = "00000000-0000-4000-8000-000000000001"
RUN = "a" * 40
DATE = "2026-12-20T10:00:00Z"
SUMMARY = dict(run_id=RUN, space_id=SPACE, space_name="Search quality", date=DATE, rows_scored=2,
               rows_verified=1, rows_failed=None, status="Partially verified")
CONNECTION = dict(framework="ragas", space_id=SPACE, space_name="Search quality",
                  categories=["accuracy"], metrics=["faithfulness", "relevancy"], last_run=SUMMARY)
API = "/jm/brain/api/integrations"


def receipt(i: int) -> str:
    return str(UUID(int=i + 1))


def scored(i: int) -> dict:
    return dict(receipt_id=receipt(i), category="accuracy", action="pass", tier="PROPOSE",
                confidence=.8, revision=1, ranked=[
                    dict(action="pass", probability=.8, distance=.2),
                    dict(action="review", probability=.2, distance=.8)])


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("brain-web")
    subprocess.run(["node", "node_modules/vite/bin/vite.js", "build", "--outDir", str(output)],
                   cwd=FRONTEND, check=True)
    return output


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser: Browser, bundle: Path) -> Iterator[Page]:
    context = browser.new_context(viewport={"width": 1440, "height": 900},
                                  permissions=["clipboard-read", "clipboard-write"])
    p = context.new_page()
    p.add_init_script("localStorage.setItem('jm.brain.apiKey', 'fixture-key')")

    def serve(route: Route) -> None:
        url = urlparse(route.request.url)
        path = url.path
        if path.startswith(("/jm/v1/", API)):
            assert route.request.headers["x-api-key"] == "fixture-key"
        if path == API:
            route.fulfill(json=[CONNECTION])
        elif path == API + "/ragas/runs":
            route.fulfill(json=[SUMMARY])
        elif path == API + f"/ragas/runs/{RUN}/export":
            assert parse_qs(url.query)["space_id"] == [SPACE]
            route.fulfill(content_type="text/csv", body=(
                "receipt_id,date,category,action,confidence,verification,factor_faithfulness,factor_relevancy\r\n"
                f"{receipt(0)},{DATE},accuracy,pass,0.8,CONFIRM,0.8,0.7\r\n"
                f"{receipt(1)},{DATE},accuracy,pass,0.8,Unverified,0.8,0.7\r\n"
            ))
        elif path == "/jm/v1/usage":
            route.fulfill(json=dict(plan="pro", tenant_id="workspace", scored=2, verified=1, quota=10000,
                month="2026-12-01", tier="pro", decisions_this_month=2, decisions_limit=10000,
                spaces_used=1, spaces_limit=15, entities_used=0, entities_limit=None, scans_this_month=0,
                scans_limit=None, billing_period_start="2026-12-01", billing_period_end="2027-01-01",
                days_remaining=12, usage_pct=.02, accrued_usd="0"))
        elif path == "/jm/v1/spaces":
            route.fulfill(json=dict(items=[dict(id=SPACE, revision=1, config=dict(name="Search quality", oracle_policy="reported",
                categories=["accuracy"], factors=["faithfulness", "relevancy"], actions=["pass","review"]))],
                next_cursor=None))
        elif path.endswith("/ledger"):
            rows = [dict(event_id=receipt(i), at=DATE, kind="score", reference_id=label,
                         reference_tags=["framework-ragas", "run-" + tag], factors=[.8, .7],
                         data=scored(i))
                    for i, (label, tag) in enumerate([("matched-item", RUN), ("other-item", "other")])]
            route.fulfill(json=dict(items=rows, next_cursor=None))
        elif path.endswith("/cohorts/alerts"):
            route.fulfill(json={"alerts":[]})
        elif path.endswith("/dashboard"):
            route.fulfill(json={"verified":1,"total_decisions":2,"accuracy":1})
        elif path.startswith("/jm/brain/assets/"):
            route.fulfill(path=bundle / "assets" / Path(path).name)
        elif path.startswith("/jm/brain/"):
            route.fulfill(path=bundle / "index.html")
        else:
            route.fulfill(status=404, json={"detail": "Unavailable"})

    p.route("**/*", serve)
    yield p
    context.close()


def fits(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_navigation(page: Page) -> None:
    page.set_viewport_size({"width":375,"height":812})
    page.goto(BASE + "spaces")
    page.get_by_role("button", name="Open navigation").click()
    page.get_by_role("link", name="Integrations", exact=True).click()
    expect(page.get_by_role("heading", name="Connect a scorer")).to_be_visible()
    fits(page)


def test_cards(page: Page) -> None:
    page.goto(BASE + "#integrations")
    expect(page.get_by_role("link", name="Run history", exact=True)).to_be_visible()
    for name in ("DeepEval", "Custom Judge"):
        expect(page.get_by_role("button", name=name + " coming soon")).to_be_disabled()
    for width in (1440, 375):
        page.set_viewport_size({"width": width, "height": 900})
        fits(page)


def test_connected(page: Page) -> None:
    page.goto(BASE + "integrations")
    panel = page.get_by_role("region", name="Search quality")
    expect(panel).to_contain_text("faithfulness, relevancy")
    expect(panel).to_contain_text("accuracy")
    expect(panel).to_contain_text("2 decisions · 1 verified")
    expect(panel).to_contain_text("2026")


def test_setup(page: Page) -> None:
    page.route("**" + API, lambda route: route.fulfill(json=[]))
    page.goto(BASE + "integrations")
    panel = page.get_by_role("region", name="Set up Ragas")
    expect(panel).to_contain_text('pip install "graph-attention-engine[ragas]>=0.11.3"')
    expect(panel.get_by_role("link", name="Create space")).to_be_visible()
    expect(panel.get_by_role("button", name="Run evaluation")).to_be_visible()
    expect(panel.get_by_role("link", name="Watch the quickstart video")).to_have_attribute(
        "href", "https://youtu.be/HGqdlgyQ0Xc")


def test_dashboard_filter(page: Page) -> None:
    page.goto(BASE + "integrations")
    page.get_by_role("link", name="View results").click()
    expect(page).to_have_url(BASE + "?space_id=" + SPACE)
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
    expect(page.get_by_role("heading", name="Search quality")).to_be_visible()
    expect(page.get_by_text("other-item")).to_be_visible()


def test_copy(page: Page) -> None:
    page.set_viewport_size({"width":375,"height":812})
    page.goto(BASE + "integrations")
    page.get_by_role("button", name="Run evaluation").click()
    dialog = page.get_by_role("dialog", name="Run evaluation")
    dialog.get_by_role("button", name="Copy to clipboard").click()
    expect(dialog.get_by_role("status")).to_have_text("Copied to clipboard")
    code = page.evaluate("navigator.clipboard.readText()")
    assert code.splitlines() == dialog.locator("pre").inner_text().splitlines()
    assert 'space_name="Search quality"' in code and "fixture-key" not in code
    compile(code, "<modal>", "exec")
    for width in (375, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        fits(page)
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()


def test_history(page: Page) -> None:
    page.set_viewport_size({"width":375,"height":812})
    page.goto(BASE + "integrations")
    page.get_by_role("link", name="View run history").click()
    expect(page.get_by_role("columnheader")).to_have_text(
        ["Run ID","Space","Date","Rows scored","Rows verified","Rows failed","Status","Export"])
    expect(page.get_by_role("row").last).to_contain_text("Unavailable")
    for width in (375, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        fits(page)
    page.get_by_role("link", name=RUN).click()
    expect(page.get_by_text("matched-item")).to_be_visible()
    expect(page.get_by_text("other-item")).to_have_count(0)


def test_export(page: Page) -> None:
    page.goto(BASE + "integrations/ragas")
    page.route("**/export?*", lambda r: r.fulfill(status=503), times=1)
    page.get_by_role("button", name="Export CSV").click()
    expect(page.get_by_role("alert")).to_contain_text("Export failed")
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Export CSV").click()
    assert downloaded.value.suggested_filename.endswith(".csv")
    path = downloaded.value.path()
    assert path
    fields, reviewed, pending = path.read_text().splitlines()
    assert fields.split(",")[-2:] == ["factor_faithfulness", "factor_relevancy"]
    assert reviewed.split(",")[:6] == [receipt(0), DATE, "accuracy", "pass", "0.8", "CONFIRM"]
    assert pending.split(",")[5] == "Unverified"
