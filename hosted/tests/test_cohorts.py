"""Cohort contracts against real migrated decisions, observations and HTTP scoring."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, insert, update

from jm_hosted.db.models import decisions, observations
from jm_hosted.routers.cohorts import history_query
from jm_hosted.scoring.cohort import (
    Sample,
    compute_cohort_accuracy,
    compute_timeline_windows,
    detect_regression,
)
from tests.ops_helpers import account
from tests.p3_helpers import tenant
from tests.test_concurrency import pg_schema  # noqa: F401

AGENTS = [str(UUID(int=i + 1)) for i in range(100)]
DAY = timedelta(days=1)


class Dataset:
    def __init__(self, client, headers, tid, sid, engine, now):
        self.client, self.headers, self.tid, self.sid = client, headers, tid, sid
        self.engine, self.now = engine, now
        self.base = f"/v1/spaces/{sid}"

    def seed(
        self, agent, correct, wrong=0, pending=0, *, age=0, category="routine", tags=(), provisional=False
    ):
        ds, obs = [], []
        for i in range(correct + wrong + pending):
            rid = str(uuid4())
            at = self.now - age * DAY - timedelta(seconds=i + 1)
            ds.append(
                dict(
                    receipt_id=rid,
                    tenant_id=self.tid,
                    space_id=self.sid,
                    request_key=str(uuid4()),
                    request_hash="fixture",
                    mac_key_version=1,
                    reference_id="case-fixture",
                    reference_tags=list(tags),
                    category=category,
                    factors=[0.5],
                    tenant_zdr=False,
                    agent_id=agent,
                    action="go",
                    cold_action="go",
                    score_response={},
                    revision=0,
                    scored_at=at,
                )
            )
            verdicts = ["NO_LABEL"] if provisional else []
            if i < correct + wrong:
                verdicts.append("CONFIRM" if i < correct else "OVERRIDE")
            for v in verdicts:
                obs.append(
                    dict(
                        id=str(uuid4()),
                        receipt_id=rid,
                        evidence_id=v,
                        evidence_hash="fixture",
                        observed_at=at,
                        verified_at=at,
                        oracle_version="fixture",
                        verdict=v,
                        executed_action="go",
                        resolved_action=None if v == "NO_LABEL" else ("go" if v == "CONFIRM" else "wait"),
                        response={},
                    )
                )
        with self.engine.begin() as conn:
            if ds:
                conn.execute(insert(decisions), ds)
            if obs:
                conn.execute(insert(observations), obs)

    def get(self, suffix="", **params):
        return self.client.get(self.base + "/cohorts" + suffix, params=params, headers=self.headers)

    def listing(self, **params):
        result = self.get(**params)
        assert result.is_success, result.text
        return result.json()["cohorts"]

    def alerts(self):
        return self.get("/alerts").json()["alerts"]

    def issue(self, agent):
        result = self.client.post(
            self.base + "/score",
            headers={**self.headers, "Idempotency-Key": str(uuid4())},
            json={
                "reference": {"reference_id": "case-cohort", "reference_tags": ["night"]},
                "agent_id": agent,
                "category": "routine",
                "factors": {"age": 0.5},
            },
        )
        assert result.is_success, result.text
        return result.json()

    def verify(self, decision, correct):
        action = decision["action"]
        alternate = "wait" if action == "go" else "go"
        r = self.client.post(
            self.base + "/verify",
            headers=self.headers,
            json={
                "receipt_id": decision["receipt_id"],
                "executed_action": action if correct else alternate,
                "evidence_id": "review",
                "observed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        assert r.is_success, r.text
        assert r.json()["verdict"] == ("CONFIRM" if correct else "OVERRIDE")


@pytest.fixture
def data(db_client, migrated_url, monkeypatch):
    tid, headers = tenant(db_client)
    created = db_client.post(
        "/v1/spaces",
        headers=headers,
        json={
            "name": "cohort-quality",
            "categories": ["routine", "urgent"],
            "actions": ["go", "wait"],
            "factors": ["age"],
            "oracle_policy": "fixture",
        },
    )
    assert created.is_success
    engine = create_engine(migrated_url)
    # Permit this dedicated fixture to score >60 receipts in one synthetic minute.
    from jm_hosted.db.models import monthly_usage

    with engine.begin() as c:
        c.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan="pro"))
    now = datetime.now(timezone.utc) + timedelta(minutes=5)
    monkeypatch.setattr("jm_hosted.routers.cohorts.server_now", lambda: now)
    try:
        yield Dataset(db_client, headers, tid, created.json()["id"], engine, now)
    finally:
        engine.dispose()


def test_empty(data):
    assert data.listing() == [] and data.alerts() == []


def test_sorted_counts(data):
    for i, n in enumerate([10, 3, 20]):
        data.seed(AGENTS[i], n)
    assert [(r["group_key"], r["decision_count"]) for r in data.listing()] == [
        (AGENTS[2], 20),
        (AGENTS[0], 10),
        (AGENTS[1], 3),
    ]


@pytest.mark.parametrize(
    "group,expected", [("category", "routine"), ("agent_id", AGENTS[0]), ("tag", "night")]
)
def test_group(data, group, expected):
    data.seed(AGENTS[0], 8, 2, tags=["night", "night"])
    (row,) = data.listing(group_by=group)
    assert row["group_key"] == expected and row["decision_count"] == 10 and row["accuracy"] == 0.8


@pytest.mark.parametrize("period,count", [("7d", 1), ("30d", 3), ("all", 6)])
def test_period(data, period, count):
    for n, age in [(1, 2), (2, 9), (3, 31)]:
        data.seed(AGENTS[0], n, age=age)
    assert data.listing(period=period)[0]["decision_count"] == count


@pytest.mark.parametrize("metric,value", [("accuracy", 0.75), ("q", 0.75), ("alpha", 0.8), ("count", 5)])
def test_metric_and_final_only(data, metric, value):
    data.seed(AGENTS[0], 3, 1, 1, provisional=True)
    (r,) = data.listing(metric=metric)
    assert r["metric_value"] == value and r["verified_count"] == 4


def test_no_labels(data):
    data.seed(AGENTS[0], 0, pending=10, provisional=True)
    (row,) = data.listing()
    assert row["accuracy"] is None and row["gate_status"] == "CLOSED"


def test_no_attribution(data):
    data.seed(None, 3, tags=["shift-a", "team-x"])
    assert not data.listing()
    assert (
        len(data.listing(group_by="tag")) == 2 and data.listing(group_by="category")[0]["decision_count"] == 3
    )


def test_trend(data):
    data.seed(AGENTS[0], 9, 1, age=10)
    data.seed(AGENTS[0], 7, 3)
    assert data.listing(period="7d")[0]["trend_7d"] == pytest.approx(-0.2)


@pytest.mark.parametrize("param", ["period", "metric", "group_by"])
def test_invalid_query(data, param):
    assert data.get(**{param: "bad"}).status_code == 422


@pytest.mark.parametrize("agent", ["bogus", AGENTS[99]])
def test_missing_agent(data, agent):
    assert data.get("/" + agent).status_code == 404


def test_agent_categories(data):
    data.seed(AGENTS[0], 7, 3)
    data.seed(AGENTS[0], 30, category="urgent")
    detail = data.get("/" + AGENTS[0]).json()
    assert detail["decision_count"] == detail["verified_count"] == 40
    assert [(c["category"], c["accuracy"], c["gate_status"]) for c in detail["per_category"]] == [
        ("routine", 0.7, "CLOSED"),
        ("urgent", 1, "OPEN"),
    ]
    assert [c["accuracy"] for c in detail["per_category"]] == sorted(
        r["accuracy"] for r in data.listing(group_by="category")
    )


def test_timeline(data):
    data.seed(AGENTS[0], 50, age=10)
    data.seed(AGENTS[0], 50)
    detail = data.get("/" + AGENTS[0]).json()
    windows = detail["timeline"]
    assert len(windows) == detail["trend_windows"] == 10 and sum(w["decision_count"] for w in windows) == 100
    assert (
        len(
            {
                datetime.fromisoformat(w["window_end"]) - datetime.fromisoformat(w["window_start"])
                for w in windows
            }
        )
        == 1
    )
    assert all(a["window_end"] == b["window_start"] for a, b in zip(windows, windows[1:]))


@pytest.mark.parametrize("correct,fires", [(15, True), (17, False), (16, False), (18, False)])
def test_accuracy_drop(data, correct, fires):
    data.seed(AGENTS[0], 18, 2, age=5)
    data.seed(AGENTS[0], correct, 20 - correct)
    alerts = [a for a in data.alerts() if a["alert_type"] == "accuracy_drop"]
    assert bool(alerts) == fires
    if fires:
        assert alerts[0]["delta"] == pytest.approx(-0.15) and alerts[0]["baseline_value"] == 0.9
        assert datetime.fromisoformat(alerts[0]["detected_at"]) == data.now


def test_shadow(data):
    data.seed(AGENTS[0], 1, 2)
    data.seed(AGENTS[1], 80)
    (alert,) = data.alerts()
    assert (
        alert["agent_id"] == AGENTS[0] and alert["alert_type"] == "shadow_divergence" and alert["delta"] < 0
    )


def test_stale_resolves(data):
    for i in range(3):
        data.seed(AGENTS[i], 1, age=8)
    assert {a["agent_id"] for a in data.alerts() if a["alert_type"] == "stale"} == set(AGENTS[:3])
    data.seed(AGENTS[0], 1)
    assert all(a["agent_id"] != AGENTS[0] for a in data.alerts())


def test_alert_settings(data):
    state = data.client.app.state
    state.settings = state.settings.model_copy(update={"jm_cohort_stale_days": 20, "jm_cohort_drop_pp": 25})
    data.seed(AGENTS[0], 1, age=12)
    data.seed(AGENTS[1], 10, age=4)
    data.seed(AGENTS[1], 8, 2)
    assert not any(a["alert_type"] in ("accuracy_drop", "stale") for a in data.alerts())


def test_tenant_boundary(data):
    headers = account(data.client, "starter")[1]
    data.seed(AGENTS[0], 2)
    for suffix in ["", "/alerts", "/" + AGENTS[0]]:
        assert data.client.get(data.base + "/cohorts" + suffix, headers=headers).status_code == 404


@pytest.mark.parametrize("agent_count", [100, 200])
def test_index_and_volume(data, agent_count):
    for i in range(agent_count):
        data.seed(str(UUID(int=i + 1)), 8, 2)
    started = perf_counter()
    rows = data.listing()
    assert perf_counter() - started < 2
    assert len(rows) == agent_count and sum(r["decision_count"] for r in rows) == agent_count * 10
    query = history_query(data.tid, UUID(data.sid), data.now, None, AGENTS[0], None, False, False, 30)
    sql = str(query.compile(data.engine, compile_kwargs={"literal_binds": True}))
    with data.engine.connect() as conn:
        plan = conn.exec_driver_sql("EXPLAIN QUERY PLAN " + sql).all()
    assert "ix_decisions_space_agent_created" in str(plan)


def test_parallel_score_and_reads(data):
    data.seed(AGENTS[0], 50)
    with ThreadPoolExecutor(max_workers=5) as pool:
        reads = [pool.submit(data.listing) for _ in range(4)]
        receipt = pool.submit(data.issue, AGENTS[0]).result(timeout=5)
        assert receipt["receipt_id"] and all(f.result(timeout=5) for f in reads)
    assert data.listing()[0]["decision_count"] == 51


def test_agent_regression_lifecycle(data):
    for i, agent in enumerate(AGENTS[:5]):
        for j in range(10):
            receipt = data.issue(agent)
            if j < 8:
                data.verify(receipt, j < 8 - i % 2)
    counts = {r["group_key"]: r for r in data.listing()}
    assert all(
        counts[a]["verified_count"] == 8 and counts[a]["accuracy"] == (8 - i % 2) / 8
        for i, a in enumerate(AGENTS[:5])
    )
    with data.engine.begin() as conn:
        conn.execute(
            update(decisions).where(decisions.c.space_id == data.sid).values(scored_at=data.now - 2 * DAY)
        )
    agent = AGENTS[3]
    for j in range(10):
        data.verify(data.issue(agent), j < 6)
    (drop,) = [a for a in data.alerts() if a["alert_type"] == "accuracy_drop"]
    assert (drop["agent_id"], drop["category"], drop["baseline_value"], drop["current_value"]) == (
        agent,
        "routine",
        0.875,
        0.6,
    )
    assert drop["delta"] == pytest.approx(-0.275)
    for _ in range(20):
        data.verify(data.issue(agent), True)
    assert not any(a["alert_type"] == "accuracy_drop" for a in data.alerts())


@pytest.mark.parametrize("correct,wrong,pending,accuracy", [(8, 0, 0, 1.0), (0, 0, 2, None), (2, 2, 3, 0.5)])
def test_accuracy_unit(correct, wrong, pending, accuracy):
    now = datetime.now(timezone.utc)
    q = compute_cohort_accuracy(
        [
            Sample(now, None, "x", (), v, n)
            for v, n in [("CONFIRM", correct), ("OVERRIDE", wrong), (None, pending)]
        ]
    )
    assert q.accuracy == accuracy and q.verified_count == correct + wrong


@pytest.mark.parametrize("drop,expected", [(0.15, True), (0.05, False), (0.10, False)])
def test_drop_unit(drop, expected):
    assert detect_regression(0.90 - drop, 0.90, 10) == expected


def test_windows_unit():
    now = datetime.now(timezone.utc)
    rows = [Sample(now + timedelta(seconds=i), None, "routine", (), "CONFIRM") for i in range(100)]
    assert [w.decision_count for w in compute_timeline_windows(rows)] == [10] * 10
    assert compute_timeline_windows([]) == []


@pytest.mark.asyncio
async def test_postgres_index_and_live_writer(pg_schema, api_environment):
    import asyncio
    from sqlalchemy.engine import make_url
    from tests.test_concurrency import _input, _score, _setup

    store = pg_schema.store()
    engine = create_engine(
        make_url(pg_schema.url).set(drivername="postgresql+psycopg2"),
        connect_args={"options": "-csearch_path=" + pg_schema.schema},
    )
    try:
        owner, (space,) = await _setup(store, paid=True)
        now = datetime.now(timezone.utc)
        fixture = Dataset(None, {}, owner, str(space), engine, now)
        for agent in AGENTS:
            fixture.seed(agent, 8, 2, tags=["shift"])
        query = history_query(owner, space, now, now - 30 * DAY, AGENTS[0], None, True, False, 30)
        with engine.begin() as conn:
            conn.exec_driver_sql("ANALYZE decisions")
            sql = str(query.compile(engine, compile_kwargs={"literal_binds": True}))
            plan = conn.exec_driver_sql("EXPLAIN " + sql).all()
            assert "ix_decisions_space_agent_created" in str(plan)
        async with store.sessions() as reader:
            rows = (await reader.execute(query)).mappings().all()
            assert sum(r["n"] for r in rows) == 10 and all(r["reference_tags"] == ["shift"] for r in rows)
            # The reader transaction stays open until the concurrent score commits.
            issued = await asyncio.wait_for(_score(store, owner, space, _input("cohort-probe")), timeout=5)
            assert issued.receipt_id
    finally:
        await store.engine.dispose()
        engine.dispose()


def test_combined_mount_and_memory_attribution(api_environment, headers, monkeypatch):
    from jm_hosted.main import create_app

    monkeypatch.delenv('DATABASE_URL', raising=False)
    import combined_app
    from fastapi.testclient import TestClient

    monkeypatch.setattr(combined_app.app, "state", create_app(in_memory=True).state)
    combined_app.app.state.fixture_plans = {"tenant-a": "pro"}
    with_client = TestClient(combined_app.app, headers=headers)
    try:
        created = with_client.post(
            "/jm/v1/spaces",
            json={
                "name": "monitor",
                "categories": ["routine"],
                "actions": ["go", "wait"],
                "factors": ["age"],
                "oracle_policy": "fixture",
            },
        )
        path = "/jm/v1/spaces/" + created.json()["id"]
        result = with_client.post(
            path + "/score",
            json={
                "reference": {"reference_id": "cohort", "reference_tags": ["shift"]},
                "agent_id": AGENTS[0],
                "category": "routine",
                "factors": {"age": 0.5},
            },
        )
        assert result.status_code == 201, result.text
        for suffix in ("", "/alerts", "/" + AGENTS[0]):
            assert with_client.get(path + "/cohorts" + suffix).status_code == 200
        (row,) = with_client.get(path + "/cohorts?group_by=tag").json()["cohorts"]
        assert row["group_key"] == "shift" and row["decision_count"] == 1
    finally:
        with_client.close()
