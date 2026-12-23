"""JM-R1 issuance, review routing and paired-outcome measurement contracts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.db.models import decisions
from jm_hosted.scoring.uncertainty import uncertainty_score
from tests.p2_helpers import score_case, verify_case
from tests.ops_helpers import account
from tests.p3_helpers import isolated_app
from jm_hosted.storage.postgres import PostgresStore
from tests.test_security import security_db  # noqa: F401

pytestmark = pytest.mark.usefixtures("paid_memory_tenants")


CONFIG = dict(name="review-routing", categories=["routine", "urgent"], actions=["go", "wait"],
              factors=["age"], prior=[0., 1., 0., 1.], oracle_policy="fixture")


def create(client, headers, **changes):
    response = client.post("/v1/spaces", headers=headers, json={**CONFIG, **changes})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def body(value, category="routine"):
    return dict(reference={"reference_id": "routing-case"}, factors={"age": value}, category=category)


def read(client, headers, sid, path="queue", **params):
    result = client.get(f"/v1/spaces/{sid}/verify/{path}", headers=headers, params=params)
    assert result.status_code == 200, result.text
    return result.json()


def verify(client, headers, sid, receipt, *, override=False):
    action = receipt["action"]
    if override:
        action = "wait" if action == "go" else "go"
    result = client.post(f"/v1/spaces/{sid}/verify", headers=headers, json=dict(receipt_id=receipt["receipt_id"],
        evidence_id="routing-outcome", executed_action=action, observed_at=datetime.now(timezone.utc).isoformat()))
    assert result.status_code == 200, result.text
    assert result.json()["verdict"] == ("OVERRIDE" if override else "CONFIRM")
    return result.json()


@pytest.mark.parametrize("distances,expected", [
    ([2., 2., 2.], 1.), ([0., 0.], 1.), ([0., 100., 150.], 0.),
    ([1., 2., 3.], .5), ([1., 3.], .5), ([1., 2., 3., 4., 5., 6.], 2/7),
    ([1e308, 1e308], 1.), ([5e-324, 5e-324], 1.)])
def test_distance_contract(distances, expected):
    assert uncertainty_score(distances) == pytest.approx(expected)


@pytest.mark.parametrize("distances", [[], [-1., 1.], [float("nan")], [float("inf")]])
def test_invalid_distance_is_not_ranked(distances):
    with pytest.raises(ValueError):
        uncertainty_score(distances)


def test_score_contract_and_routed_score(client, headers):
    sid = create(client, headers, effective_from="2026-01-01")
    explicit = score_case(client, sid, headers, body(.3))
    response = client.post("/v1/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                           json={**body(.3), "as_of": "2026-12-21"})
    assert response.status_code == 201, response.text
    u = explicit["uncertainty_score"]
    assert isinstance(u, float) and 0 < u < 1
    assert u == uncertainty_score(r["distance"] for r in explicit["ranked"])
    assert response.json()["uncertainty_score"] == u


@pytest.mark.parametrize("backend", ["client", "db_client"])
def test_queue_order_limits_filters_and_panel(request, backend, headers):
    client = request.getfixturevalue(backend)
    if backend == "db_client":
        _, headers = account(client, "pro")
    sid = create(client, headers)
    values = [.5, .15, 0., .4, 1., .1, .19]
    issued = [score_case(client, sid, headers, body(v, "urgent" if i == 3 else "routine"))
              for i, v in enumerate(values)]
    queue = read(client, headers, sid)
    assert [r["uncertainty_score"] for r in queue] == sorted((s["uncertainty_score"] for s in issued), reverse=True)
    assert queue[0] == dict(receipt_id=issued[0]["receipt_id"], reference_id="routing-case", category="routine",
        recommended_action=issued[0]["action"], uncertainty_score=1., scored_at=queue[0]["scored_at"], factors={"age": .5})
    assert datetime.fromisoformat(queue[0]["scored_at"]).tzinfo is not None
    assert read(client, headers, sid, limit=5) == queue[:5]
    assert read(client, headers, sid, category="urgent") == [r for r in queue if r["category"] == "urgent"]
    assert read(client, headers, sid, min_uncertainty=.5) == [r for r in queue if r["uncertainty_score"] >= .5]
    panel = client.get(f"/v1/spaces/{sid}/feedback/pending?priority=uncertainty&limit=2&offset=1", headers=headers)
    assert panel.status_code == 200 and panel.json()["has_more"]
    assert [r["receipt_id"] for r in panel.json()["items"]] == [r["receipt_id"] for r in queue[1:3]]


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "category=absent", "min_uncertainty=-0.1",
                                    "min_uncertainty=1.1", "min_uncertainty=NaN"])
def test_invalid_filters(client, headers, query):
    sid = create(client, headers)
    assert client.get(f"/v1/spaces/{sid}/verify/queue?{query}", headers=headers).status_code == 422


@pytest.mark.parametrize("route", ["queue", "stats"])
def test_access_controls(db_client, route):
    tid, headers = account(db_client, "pro")
    sid = create(db_client, headers)
    path = f"/v1/spaces/{sid}/verify/{route}"
    assert db_client.get(path).status_code == 401
    def key_for(role):
        key = db_client.post(f"/v1/tenants/{tid}/keys", headers=headers, json={"role": role})
        return {"Authorization": "Bearer " + key.json()["api_key"]}
    assert db_client.get(path, headers=key_for("scorer")).status_code == 403
    assert db_client.get(path, headers=key_for("verifier")).status_code == 200
    _, other = account(db_client, "pro")
    assert db_client.get(path, headers=other).status_code == 404
    assert db_client.get(f"/v1/spaces/{uuid4()}/verify/{route}", headers=headers).status_code == 404


def test_empty_and_zero_denominators(client, headers):
    sid = create(client, headers)
    assert read(client, headers, sid) == []
    stats = read(client, headers, sid, "stats")
    assert stats["verification_rate"] == 0 and stats["accuracy_lift_per_100"] is None
    assert stats["correction_rate_ratio"] is None and stats["budget_efficiency"] == "insufficient data"
    receipt = score_case(client, sid, headers, body(.45))
    assert read(client, headers, sid, "stats")["verification_rate"] == 0
    verify(client, headers, sid, receipt)
    assert read(client, headers, sid) == []
    stats = read(client, headers, sid, "stats")
    assert stats["correction_rate_ratio"] is None and stats["accuracy_lift_per_100"] == 0


def test_unlabeled_remains_pending_until_final(client, headers):
    sid = create(client, headers)
    payload = body(.3)
    receipt = score_case(client, sid, headers, payload)
    _, pending = verify_case(client, sid, headers, payload, receipt, state="pending", evidence_id="partial")
    assert pending["verdict"] == "NO_LABEL"
    assert len(read(client, headers, sid)) == 1
    assert read(client, headers, sid, "stats")["total_verified"] == 0
    verify(client, headers, sid, receipt)
    assert read(client, headers, sid) == []


def test_legacy_receipt_replay_act_filter_and_zdr(db_client, migrated_url):
    _, headers = account(db_client, "pro", zdr=True)
    sid = create(db_client, headers)
    h = {**headers, "Idempotency-Key": str(uuid4())}
    url = f"/v1/spaces/{sid}/score"
    old = db_client.post(url, headers=h, json=body(.35)).json()
    other = score_case(db_client, sid, headers, body(.5))
    engine = create_engine(migrated_url)
    try:
        with engine.begin() as connection:
            for r in (old, other):
                where = decisions.c.receipt_id == r["receipt_id"]
                stored = connection.execute(select(decisions.c.score_response).where(where)).scalar_one()
                assert isinstance(stored, dict)
                stored.pop("uncertainty_score")
                if r is other:
                    stored["tier"] = "ACT"
                connection.execute(update(decisions).where(where).values(score_response=stored))
        row, = read(db_client, headers, sid)
        assert row["receipt_id"] == old["receipt_id"] and row["factors"] == {}
        assert row["uncertainty_score"] is None
        pending = f"/v1/spaces/{sid}/feedback/pending"
        for order in ("uncertainty", "oldest", "newest"):
            response = db_client.get(pending, headers=headers, params={"sort": order})
            assert response.status_code == 200
            assert {item["receipt_id"] for item in response.json()["items"]} == {old["receipt_id"], other["receipt_id"]}
        legacy_priority = db_client.get(pending, headers=headers, params={"priority": "uncertainty"})
        assert [item["receipt_id"] for item in legacy_priority.json()["items"]] == [old["receipt_id"]]
        replay = db_client.post(url, headers=h, json=body(.35))
        assert replay.status_code == 200 and replay.json()["uncertainty_score"] == old["uncertainty_score"]
        assert read(db_client, headers, sid, "stats")["total_scored"] == 2
    finally:
        engine.dispose()


@pytest.mark.parametrize("backend", ["client", "db_client"])
def test_quartile_stats_and_correction_yield(request, backend, headers):
    client = request.getfixturevalue(backend)
    if backend == "db_client":
        _, headers = account(client, "pro")
    sid = create(client, headers)
    # Rank the entire population before observing any outcomes. Five of twenty are high.
    receipts = [score_case(client, sid, headers, body(.5 if i < 5 else .1)) for i in range(20)]
    by_id = {r["receipt_id"]: r for r in receipts}
    for i, row in enumerate(read(client, headers, sid, limit=5)):
        verify(client, headers, sid, by_id[row["receipt_id"]], override=i < 4)
    for i, row in enumerate(receipts[5:10]):
        verify(client, headers, sid, row, override=i == 0)
    stats = read(client, headers, sid, "stats")
    assert stats == dict(total_scored=20, total_verified=10, verification_rate=.5, verification_budget_met=True,
        window_scored=20, window_verified=10, high_uncertainty_verified=5,
        high_uncertainty_corrections=4, low_uncertainty_verified=5, low_uncertainty_corrections=1,
        correction_rate_ratio=4., accuracy_lift_per_100=0., budget_efficiency="2x")


def test_category_workflow_and_tied_cutoff(client, headers):
    sid = create(client, headers)
    records = [score_case(client, sid, headers, body(.5, "urgent" if i % 2 else "routine")) for i in range(50)]
    by_id = {r["receipt_id"]: r for r in records}
    for row in read(client, headers, sid, category="urgent", limit=100):
        verify(client, headers, sid, by_id[row["receipt_id"]])
    assert read(client, headers, sid, category="urgent") == []
    stats = read(client, headers, sid, "stats", category="urgent")
    assert stats["total_scored"] == stats["total_verified"] == stats["high_uncertainty_verified"] == 25
    assert stats["low_uncertainty_verified"] == 0 and stats["budget_efficiency"] == "insufficient data"
    assert read(client, headers, sid, "stats", category="routine")["total_verified"] == 0


def test_concurrent_reads_and_scores(db_client):
    _, h = account(db_client, "pro")
    sid = create(db_client, h)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in range(5):
            write = pool.submit(score_case, db_client, sid, h, body(i/10))
            rows = read(db_client, h, sid)
            assert len(rows) in (i, i+1)
            assert len({r["receipt_id"] for r in rows}) == len(rows)
            assert write.result(timeout=10)["receipt_id"]
    assert len(read(db_client, h, sid)) == 5


def test_feedback_workflow_measures_paired_lift(client, headers):
    sid = create(client, headers, prior=None)
    for _ in range(20):
        receipt = score_case(client, sid, headers, body(.5))
        verify(client, headers, sid, receipt)
    base = f"/v1/spaces/{sid}/feedback"
    assert client.put(base + "/config", headers=headers, json=dict(enabled=True, min_feedback_before_update=1)).status_code == 200
    receipt = score_case(client, sid, headers, body(.3))
    top, = read(client, headers, sid)
    assert top["receipt_id"] == receipt["receipt_id"]
    verify(client, headers, sid, receipt, override=True)
    target = "wait" if receipt["action"] == "go" else "go"
    response = client.post(base, headers=headers, json=dict(receipt_id=receipt["receipt_id"], correct_action=target))
    assert response.status_code == 200 and response.json()["applied"], response.text
    learned = score_case(client, sid, headers, body(.3))
    assert learned["action"] == target
    verify(client, headers, sid, learned)
    assert read(client, headers, sid, "stats")["accuracy_lift_per_100"] == pytest.approx(100/22)


def test_postgres_legacy_and_current_scores(security_db):
    url, schema, _ = security_db
    store = PostgresStore(url, engine=create_async_engine(url, connect_args={"server_settings": {"search_path": schema}}))
    engine = create_engine(make_url(url).set(drivername="postgresql+psycopg2"),
                           connect_args={"options": "-csearch_path=" + schema})
    try:
        with TestClient(isolated_app(url, store)) as client:
            _, headers = account(client, "pro")
            sid = create(client, headers)
            current = score_case(client, sid, headers, body(.5))
            legacy = score_case(client, sid, headers, body(.24))
            with engine.begin() as conn:
                match = decisions.c.receipt_id == legacy["receipt_id"]
                saved = conn.execute(select(decisions.c.score_response).where(match)).scalar_one()
                assert isinstance(saved, dict)
                saved.pop("uncertainty_score")
                conn.execute(update(decisions).where(match).values(score_response=saved))
            rows = read(client, headers, sid)
            assert [r["receipt_id"] for r in rows] == [current["receipt_id"], legacy["receipt_id"]]
            assert rows[1]["uncertainty_score"] is None
            verify(client, headers, sid, legacy, override=True)
            stats = read(client, headers, sid, "stats")
            assert stats["total_scored"] == 2 and stats["low_uncertainty_corrections"] == 1
    finally:
        engine.dispose()


def test_twenty_verified_in_each_band(client, headers):
    sid = create(client, headers)
    samples = [score_case(client, sid, headers, body(.5 if i < 20 else .1)) for i in range(80)]
    for i, receipt in enumerate(samples[:40]):
        verify(client, headers, sid, receipt, override=i < 10 or 20 <= i < 25)
    stats = read(client, headers, sid, "stats")
    assert stats["high_uncertainty_verified"] == stats["low_uncertainty_verified"] == 20
    assert stats["correction_rate_ratio"] == 2.
    assert stats["budget_efficiency"] == "1.5x"


def test_both_mounts(api_environment, monkeypatch):
    from jm_hosted.main import create_app

    monkeypatch.delenv("DATABASE_URL", raising=False)
    import combined_app
    hosted = create_app(in_memory=True)
    hosted.state.fixture_plans = {"tenant-a": "starter"}
    monkeypatch.setattr(combined_app.app, "state", hosted.state)
    for app, prefix in ((hosted, "/v1"), (combined_app.app, "/jm/v1")):
        # Exercise the JM routes without starting the independent DLJ service.
        client = TestClient(app)
        try:
            for leaf in ("queue", "stats"):
                response = client.get(f"{prefix}/spaces/{uuid4()}/verify/{leaf}",
                                      headers={"X-API-Key": "demo-owner-a"})
                assert response.status_code == 404 and response.json()["detail"] == "Space not found"
        finally:
            client.close()
