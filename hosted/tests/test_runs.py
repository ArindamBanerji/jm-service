"""Run analytics through authenticated HTTP and the migrated receipt ledger."""
import csv
from io import StringIO
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, select, update

from jm_hosted.db.models import observations
from jm_hosted.routers import runs
from tests.ops_helpers import account
from tests.p3_helpers import space
from tests.test_zdr import _verify


@pytest.fixture
def scope(db_client):
    tid, owner = account(db_client, "pro")
    return db_client, tid, owner, space(db_client, owner)


def issue(scope, run, entity, value=.5, extra=(), legacy=False):
    client, _, headers, sid = scope
    ref = "case_" + uuid4().hex.translate(str.maketrans("0123456789abcdef", "ghijklmnopqrstuv"))
    sep = "-" if legacy else ":"
    response = client.post(f"/v1/spaces/{sid}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                           json={"category": "routine", "factors": {"age": value}, "reference": {
                               "reference_id": ref, "reference_tags": [
                                   "run" + sep + run, "entity" + sep + entity, *extra]}})
    assert response.status_code == 201, response.text
    return response.json()["receipt_id"], ref


def listing(scope, **kw):
    client, _, headers, sid = scope
    return client.post("/v1/runs/list", headers=headers, json={"space_id": sid, **kw})


def test_list_counts(scope):
    client, tid, headers, sid = scope
    receipt, ref = issue(scope, "alpha", "one", legacy=True)
    issue(scope, "alpha", "two")
    assert _verify(client, tid, headers, sid, receipt, ref).is_success
    run, = listing(scope).json()["items"]
    assert (run["run_id"], run["scored"], run["verified"]) == ("alpha", 2, 1)
    assert run["failed"] is run["completed_at"] is None


def test_snapshot_pagination(scope):
    for run in ("older", "newer"):
        issue(scope, run, "one")
    page = listing(scope, limit=1).json()
    assert page["items"][0]["run_id"] == "newer"
    issue(scope, "later", "one")
    token = page["next_cursor"]
    rest = listing(scope, limit=1, cursor=token).json()
    assert [r["run_id"] for r in rest["items"]] == ["older"]
    assert rest["next_cursor"] is None
    assert listing(scope, cursor=token + "x").status_code == 400
    assert listing(scope, cursor=token, framework="ragas").status_code == 400


def test_framework(scope):
    issue(scope, "alpha", "one", extra=["framework-ragas"])
    issue(scope, "beta", "one", extra=["framework-custom"])
    assert [r["run_id"] for r in listing(scope, framework="ragas").json()["items"]] == ["alpha"]


def test_detail(scope):
    client, tid, headers, sid = scope
    receipt, ref = issue(scope, "alpha", "one", extra=["framework_version:one", "dataset_revision:v2", "status:complete"])
    assert _verify(client, tid, headers, sid, receipt, ref).is_success
    data = client.get("/v1/runs/alpha", headers=headers).json()
    assert data["space_id"] == sid and data["config"]["factors"] == ["age"]
    assert data["rows"][0]["receipt_id"] == receipt
    assert data["rows"][0]["factors"] == {"age": .5}
    assert (data["status"], data["dataset_revision"], data["framework_version"]) == ("complete", "v2", "one")
    assert data["verified"] == 1
    assert data["gate_states"] == {}  # This review occurred after the run's completion marker.


def test_export(scope):
    client, tid, headers, sid = scope
    receipt, ref = issue(scope, "alpha", "one", extra=["row:0"])
    assert _verify(client, tid, headers, sid, receipt, ref).is_success
    issue(scope, "alpha", "two")
    response = client.get("/v1/runs/alpha/export", headers=headers)
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    first, second = csv.DictReader(StringIO(response.text))
    assert list(first) == ["row_index", "entity_id", "category", "age", "action", "confidence", "tier",
                           "verified", "executed_action", "evidence_id", "observed_at"]
    assert first["row_index"] == "0" and first["evidence_id"] and first["observed_at"]
    assert second["verified"] == "False" and second["evidence_id"] == ""


def test_large_export_is_lazy(scope, monkeypatch):
    client, tid, _, sid = scope
    issue(scope, "alpha", "one")
    consumed = []

    async def many(*args):
        for index in range(1000):
            consumed.append(index)
            yield SimpleNamespace(receipt_id=uuid4(), reference_tags=[], factors=[.5], category="routine",
                                  action="do", score_response={"confidence": .5, "tier": "shadow"},
                                  evidence_id=None, executed_action=None, observed_at=None)

    async def consume():
        request = SimpleNamespace(app=client.app, state=SimpleNamespace(
            tenant_id=tid, plan="pro", account_status="active"))
        response = await runs.export("alpha", request, UUID(sid), tid)
        chunks = response.body_iterator
        await anext(chunks)
        assert consumed == []
        count = 0
        async for _ in chunks:
            count += 1
            assert len(consumed) == count
        assert count == 1000

    monkeypatch.setattr(runs, "records", many)
    client.portal.call(consume)


def test_paired_comparison(scope):
    client, _, headers, sid = scope
    for run in ("alpha", "beta"):
        issue(scope, run, "one", .1)
        issue(scope, run, "two", .9)
        issue(scope, run, run)
    data = client.post("/v1/runs/compare", headers=headers, json={"space_id": sid, "run_ids": [
        "alpha", "beta"]}).json()
    assert (data["matched_count"], data["run1_only"], data["run2_only"]) == (2, 1, 1)
    assert data["agreements"] == 2 and data["disagreements"] == 0
    assert data["per_factor_correlation"]["age"] == pytest.approx(1)


def test_cross_space(scope):
    client, tid, headers, sid = scope
    issue(scope, "alpha", "one")
    second = client.post("/v1/spaces", headers=headers, json={"name": "other", "actions": ["do", "wait"],
                         "categories": ["routine"], "factors": ["age"], "oracle_policy": "fixture"}).json()["id"]
    issue((client, tid, headers, second), "beta", "one")
    assert client.post("/v1/runs/compare", headers=headers, json={
        "space_id": sid, "run_ids": ["alpha", "beta"]}).status_code == 404
    _, foreign = account(client, "pro")
    assert client.get("/v1/runs/alpha/export", headers=foreign).status_code == 404


def test_gate_transitions(scope, migrated_url):
    client, tid, headers, sid = scope
    db = create_engine(migrated_url)
    try:
        for index, state in enumerate(["CLOSED", "OPEN", "OPEN", "CLOSED"]):
            receipt, ref = issue(scope, "alpha", str(index))
            assert _verify(client, tid, headers, sid, receipt, ref).is_success
            with db.begin() as conn:
                match = observations.c.receipt_id == receipt
                saved = conn.scalar(select(observations.c.response).where(match))
                saved["gate"]["status"] = state
                conn.execute(update(observations).where(match).values(response=saved))
    finally:
        db.dispose()
    changes = client.get(f"/v1/gates/{sid}/history", headers=headers).json()
    assert [(c["old_state"], c["new_state"]) for c in changes] == [("CLOSED", "OPEN"), ("OPEN", "CLOSED")]
    assert changes[0]["timestamp"] <= changes[1]["timestamp"]
    assert changes[1]["trigger_decision_id"] == receipt


def test_auth(scope):
    client, _, _, sid = scope
    for path, body in [("runs/list", {"space_id": sid}), ("runs/compare", {"space_id": sid, "run_ids": ["a", "b"]}),
                       ("runs/a", None), ("runs/a/export", None), (f"gates/{sid}/history", None)]:
        result = client.request("POST" if body else "GET", "/v1/" + path, json=body,
                                headers={"X-API-Key": "wrong-key"})
        assert result.status_code == 401
