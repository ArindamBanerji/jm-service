import csv
import io
from dataclasses import replace
from uuid import UUID

import pytest

from tests.ops_helpers import account
from tests.p3_helpers import score, space
from tests.test_uncertainty import verify


@pytest.mark.parametrize("tier,fmt,allowed", [
    ("starter","csv",True), ("starter","json",False), ("pro","csv",True),
    ("pro","json",True), ("free","csv",False)])
def test_export_decision_and_outcome(db_client, tier, fmt, allowed):
    _, h = account(db_client, tier)
    sid = space(db_client, h)
    receipt = score(db_client, h, sid)
    verify(db_client, h, sid, receipt)
    r = db_client.get(f"/v1/spaces/{sid}/export?format={fmt}", headers=h)
    if not allowed:
        assert r.status_code == 403 and r.json()["detail"]["feature"] == "export_" + fmt
        return
    assert r.status_code == 200 and sid + "." + fmt in r.headers["Content-Disposition"]
    rows = r.json() if fmt == "json" else list(csv.DictReader(io.StringIO(r.text)))
    assert [row["receipt_id"] for row in rows] == [receipt["receipt_id"]]
    assert "CONFIRM" in str(rows[0]["outcome"])
    assert "content-length" not in r.headers


def test_empty_export_and_isolation(db_client):
    _, a = account(db_client, "pro")
    _, b = account(db_client, "pro")
    path = f"/v1/spaces/{space(db_client,a)}/export?format=json"
    assert db_client.get(path, headers=a).json() == []
    assert db_client.get(path, headers=b).status_code == 404


def test_export_multiple_batches(client, headers, created_space, sample_score_input):
    client.app.state.fixture_plans = {"tenant-a": "pro"}
    r = client.post(f"/v1/spaces/{created_space}/score", headers=headers, json=sample_score_input)
    assert r.status_code == 201
    d = next(iter(client.app.state.decisions.values()))
    for i in range(300):
        key = UUID(int=i)
        client.app.state.decisions[key] = replace(d, receipt_id=key)
    export = client.get(f"/v1/spaces/{created_space}/export?format=json", headers=headers)
    assert len({row["receipt_id"] for row in export.json()}) == 301


@pytest.mark.asyncio
async def test_interrupted_export_closes_source():
    from jm_hosted.routers.data_export import ExportStream
    closed = False

    async def chunks():
        nonlocal closed
        try:
            yield "first chunk"
            pytest.fail("Export continued after disconnection")
        finally:
            closed = True

    async def disconnect(message):
        if message["type"] == "http.response.body":
            raise OSError("disconnected")

    with pytest.raises(OSError):
        await ExportStream(chunks(), "text/csv", "export.csv").stream_response(disconnect)
    assert closed


def test_durable_export_uses_bounded_fetches(db_client, migrated_url):
    from sqlalchemy import event
    from tests.ops_helpers import seed_decisions
    from jm_hosted.routers.data_export import PAGE_SIZE
    _, h = account(db_client, "pro")
    sid = space(db_client, h)
    receipt = score(db_client, h, sid)["receipt_id"]
    seed_decisions(migrated_url, receipt, PAGE_SIZE * 3)
    engine = db_client.app.state.store.engine.sync_engine
    fetch_sizes = []
    def observe(conn, cursor, stmt, params, context, many):
        if "yield_per" in context.execution_options:
            fetch_sizes.append(context.execution_options["yield_per"])
    event.listen(engine, "before_cursor_execute", observe)
    try:
        result = db_client.get(f"/v1/spaces/{sid}/export?format=json", headers=h)
        assert result.status_code == 200
        assert len(result.json()) == PAGE_SIZE * 3 + 1
        assert fetch_sizes == [PAGE_SIZE]
    finally:
        event.remove(engine, "before_cursor_execute", observe)
