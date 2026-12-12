"""End-to-end regression oracles for bounded analytics and ordered queues."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import event, select, text

from db import migrate
from db.models import ApiKey, Domain, Engine, LabelLog, Prediction, RetainedText
from jm_core import DomainConfig, JudgmentMemoryEngine
from dashboard_router import cohen_kappa
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire
from tests.test_analytics import _correction, _domain, _labels, _overlap, _project

pytestmark = pytest.mark.anyio


async def test_confusion_sources_count_only_current_heads(wire):
    p = await _project(wire, "confusion-scale")
    await _correction(wire, p)
    await _correction(wire, p, prediction=True)
    await _labels(wire, p, [{"category": "C"}] * 300)
    for source, expected in (("human", 1), ("prediction", 1), ("all", 2)):
        data = (await wire.request("GET", f"/v1/projects/{p['id']}/analytics/confusion?source={source}")).json()
        assert data["matrix"][0][1] == sum(map(sum, data["matrix"])) == expected


async def test_sparse_overlap_distinguishes_disagreement_from_unobserved(wire):
    p = await _project(wire, "overlap")
    await _overlap(wire, p, [("ab", "a", "A", "x"), ("ab", "b", "B", "x"),
                             ("bc", "b", "B", "x"), ("bc", "c", "B", "x")])
    result = (await wire.request("GET", f"/v1/projects/{p['id']}/analytics/agreement")).json()
    assert result["matrix"] == [[1, 0, None], [0, 1, 1], [None, 1, 1]]


async def test_dense_overlap_is_paged_before_pair_expansion(wire):
    p = await _project(wire, "dense")
    await _overlap(wire, p, [("same", f"r{i:03}", "A", "approve") for i in range(120)])
    path = f"/v1/projects/{p['id']}/analytics/agreement"
    page = (await wire.request("GET", path, params={"limit": 4, "offset": 64, "category": "A"})).json()
    assert page["annotators"] == ["r064", "r065", "r066", "r067"]
    assert page["matrix"] == [[1.] * 4] * 4
    assert list(page["per_category"]) == ["A"]


@pytest.mark.parametrize(("left","right","expected"), [
    ([], [], None), (["A"], ["A"], None), (["A", "A"], ["A", "A"], None),
    (["A", "B"], ["A", "B"], 1.), (["A", "B"], ["B", "A"], -1.),
])
async def test_kappa_degenerate_margins(left, right, expected):
    assert cohen_kappa(left, right) == expected


async def test_score_events_and_out_of_order_intervals(wire):
    p = await _project(wire, "time-series")
    now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    await _labels(wire, p, [{"annotator_id": "a", "scored_at": now + timedelta(seconds=i)} for i in (0, 40, 10)])
    await _correction(wire, p)
    path = f"/v1/projects/{p['id']}/analytics/throughput?days=2"
    result = (await wire.request("GET", path)).json()
    assert result["summary"]["total_labels"] == 4
    assert result["annotators"][0]["avg_time_sec"] == 20
    async with wire.factory.sessions.begin() as session:
        middle = await session.scalar(select(LabelLog).where(LabelLog.annotator_id == "a",
                                        LabelLog.scored_at == now + timedelta(seconds=10)))
        await session.delete(middle)
    result = (await wire.request("GET", path)).json()
    assert result["annotators"][0]["avg_time_sec"] == 40


async def test_midnight_predecessor_only_counts_inside_requested_window(wire):
    p = await _project(wire, "midnight")
    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    await _labels(wire, p, [{"annotator_id": "r", "scored_at": midnight + timedelta(seconds=i)} for i in (-10, 10, 40)])
    path = f"/v1/projects/{p['id']}/analytics/throughput"
    one = (await wire.request("GET", path, params={"days": 1})).json()
    two = (await wire.request("GET", path, params={"days": 2})).json()
    assert one["summary"]["avg_time_sec"] == 30 and two["summary"]["avg_time_sec"] == 25
    assert one["annotators"][0]["avg_time_sec"] == 25


async def test_curve_point_budget_retains_first_window_and_last_total(wire):
    p = await _project(wire, "curve")
    now = datetime.now(timezone.utc)
    await _labels(wire, p, [{"verified_at": now + timedelta(seconds=i), "verified_outcome": i % 2 == 0}
                            for i in range(257)])
    data = (await wire.request("GET", f"/v1/projects/{p['id']}/dashboard/compounding?window=1&point_budget=8")).json()
    xs = [row["verified_count"] for row in data["points"]]
    assert len(xs) <= 8 and xs == sorted(xs) and (xs[0], xs[-1]) == (1, 257)
    assert data["current_accuracy"] == pytest.approx(129 / 257)


async def test_pending_and_sampling_keysets_preserve_ties(wire):
    p = await _project(wire, "queue-pages")
    now = datetime.now(timezone.utc)
    await _labels(wire, p, [{"confidence": .5, "scored_at": now} for _ in range(13)])
    path = f"/v1/projects/{p['id']}"
    expected = (await wire.request("GET", path + "/labels/pending")).json()
    ids: list[str] = []
    cursor = None
    for _ in range(5):
        params = {"limit": 4, "include_total": "false"}
        if cursor:
            params["after"] = cursor
        response = await wire.request("GET", path + "/labels/pending", params=params)
        assert "x-total-count" not in response.headers
        ids.extend(item["label_id"] for item in response.json())
        cursor = response.headers.get("x-next-cursor")
        if not cursor:
            break
    assert ids == [item["label_id"] for item in expected]
    first = (await wire.request("GET", path + "/next-batch?n=5")).json()
    next_page = (await wire.request("GET", path + "/next-batch", params={"after": first["next_cursor"], "n": 5})).json()
    offset = (await wire.request("GET", path + "/next-batch?n=5&offset=5")).json()
    assert next_page["items"] == offset["items"]
    assert set(item["id"] for item in first["items"]).isdisjoint(item["id"] for item in offset["items"])
    await _labels(wire, p, [{"confidence": .5}])
    await wire.request("GET", path + "/next-batch", params={"after": first["next_cursor"]}, status=409)


async def test_ready_sampling_pages_read_no_engine_or_factors(wire, db_engine):
    p = await _project(wire, "rank-cache")
    await _labels(wire, p, [{"confidence": .1}] * 80)
    path = f"/v1/projects/{p['id']}/next-batch"
    await wire.request("GET", path)
    sql = []
    def capture(conn, cursor, statement, params, context, many):
        sql.append(statement.lower())
    event.listen(db_engine.sync_engine, "before_cursor_execute", capture)
    try:
        result = (await wire.request("GET", path, params={"offset": 72, "n": 5})).json()
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", capture)
    assert len(result["items"]) == 5
    assert not any("engines.state_json" in stmt or "label_log.factors_json" in stmt for stmt in sql)
    assert any("substr" in stmt or "null" in stmt for stmt in sql if "dlj_sample_rank" in stmt)


async def test_missing_scoped_engine_pauses_sla(wire):
    p = await _project(wire, "sla-restore")
    now = datetime.now(timezone.utc)
    await _labels(wire, p, [{"annotator_id": "lost", "category": "AB"[i % 2],
                             "verified_at": now, "verified_outcome": True} for i in range(50)])
    data = (await wire.request("GET", f"/v1/projects/{p['id']}/sla")).json()
    assert data["verified_count"] == 50 and data["gate_status"] == "paused"
    assert not data["auto_approve_active"] and data["repair_required"]
    domain = await _domain(wire, p)
    async with wire.factory.sessions.begin() as session:
        project = await session.get(Domain, domain.id)
        payer = (await session.scalars(select(ApiKey).where(ApiKey.tenant_id == domain.tenant_id))).one()
        project.automation_enabled = True
        payer.subscription_state, payer.tier = "active", "professional"
        session.add(Engine(domain_id=domain.domain_id, tenant_id=domain.tenant_id,
                           annotator_id="lost", state_json={}))
    path = f"/v1/projects/{p['id']}/sla"
    broken = (await wire.request("GET", path)).json()
    assert broken["repair_required"] and not broken["auto_approve_active"]
    async with wire.factory.sessions.begin() as session:
        snapshot = (await session.scalars(select(Engine).where(Engine.annotator_id == "lost"))).one()
        restored = JudgmentMemoryEngine(DomainConfig.from_dict(domain.config_json))
        restored.conservation.total_verified = 50
        restored.conservation.category_coverage = {"A": 25, "B": 25}
        restored.conservation.rolling_accuracy = 1.
        snapshot.state_json = restored.export_state()
    repaired = (await wire.request("GET", path)).json()
    assert not repaired["repair_required"] and repaired["auto_approve_active"]


async def test_revision_four_round_trip_preserves_existing_scores(wire, db_engine):
    p = await _project(wire, "v4")
    await _correction(wire, p)
    async with db_engine.begin() as conn:
        await conn.run_sync(migrate.downgrade_revision_4)
        await conn.run_sync(migrate.upgrade_revision_4)
        assert await conn.scalar(text("SELECT count(*) FROM dlj_score_time")) == 1
    result = (await wire.request("GET", f"/v1/projects/{p['id']}/analytics/throughput")).json()
    assert result["summary"]["total_labels"] == 1


async def test_first_classification_and_inherited_scores(wire):
    project = await _project(wire, "new-classification")
    domain = await _domain(wire, project)
    now = datetime.now(timezone.utc)
    async with wire.factory.sessions.begin() as session:
        root = LabelLog(tenant_id=domain.tenant_id, domain_id=domain.domain_id, label_id="root", factors_json={})
        session.add(root)
        await session.flush()
        root.scored_at = None
        await session.flush()
        parent = root
        for index in range(3):
            child = LabelLog(tenant_id=domain.tenant_id, domain_id=domain.domain_id, label_id=f"rev-{index}",
                             category="B", prior_revision_id=str(parent.id), scored_at=now, factors_json={},
                             verified_at=now if index == 2 else None, verified_outcome=True if index == 2 else None)
            session.add(child)
            parent.superseded_by = child.label_id
            await session.flush()
            parent = child
    result = (await wire.request("GET", f"/v1/projects/{project['id']}/analytics/throughput?days=1")).json()
    assert result["daily"][0]["labels"] == 1 and result["daily"][0]["verified"] == 1


async def test_prediction_summaries_bound_source_text_and_respect_expiry(wire):
    project = await _project(wire, "summary-size")
    domain = await _domain(wire, project)
    path = f"/v1/projects/{project['id']}"
    await wire.request("PATCH", path + "/consent", json={"content_consent": True})
    now = datetime.now(timezone.utc)
    document = "x" * 32_000
    async with wire.factory.sessions.begin() as session:
        for i in range(200):
            identity = uuid4()
            row = LabelLog(id=identity, label_id=f"doc-{i}", tenant_id=domain.tenant_id, domain_id=domain.domain_id,
                           scored_at=now, category="A", recommended_action="approve", factors_json={})
            session.add(row)
            await session.flush()
            session.add_all([RetainedText(label_log_id=identity, text=document, created_at=now - timedelta(days=1),
                                          expires_at=now + timedelta(minutes=30 if i % 2 else -30)),
                             Prediction(project_id=domain.id, original_label_log_id=identity, current_label_log_id=identity,
                                        source="model", model_version="v1", original_content={}, original_category="A",
                                        model_confidence=.8, dlj_confidence=.8, tier="red", recommendation="approve",
                                        gate_snapshot={}, decision_reason="review", state="pending", imported_at=now)])
    response = await wire.request("GET", path + "/predictions?limit=200")
    data = response.json()
    assert data["categories"] == ["A", "B", "C"] and len(response.content) < 300_000
    assert sum(item["text"] == document[:80] for item in data["items"]) == 100
    assert sum(item["text"] is None for item in data["items"]) == 100
    assert all("categories" not in item and "actions" not in item for item in data["items"])
    assert (await wire.request("GET", path + "/labels/items/doc-1")).json()["text"] == document
    assert (await wire.request("GET", path + "/labels/items/doc-0")).json()["text"] is None


async def test_empty_project_uses_indexed_label_probe(wire, db_engine):
    empty = await _project(wire, "empty-probe")
    populated = await _project(wire, "full-probe")
    domain = await _domain(wire, populated)
    pg = db_engine.dialect.name == "postgresql"
    sequence = ("SELECT generate_series(1,10000) AS n" if pg else
                "WITH RECURSIVE seq(n) AS (VALUES (1) UNION ALL SELECT n+1 FROM seq WHERE n<10000) SELECT n FROM seq")
    identity = "gen_random_uuid()" if pg else "lower(hex(randomblob(16)))"
    async with db_engine.begin() as connection:
        await connection.execute(text(f"""INSERT INTO label_log(id,tenant_id,domain_id,label_id,factors_json,scored_at)
            SELECT {identity},:tenant,:domain,'probe-'||n,'{{}}',NULL FROM ({sequence}) numbers"""),
            {"tenant": domain.tenant_id, "domain": domain.domain_id})
        await connection.exec_driver_sql("ANALYZE label_log")
    captured = []
    def capture(conn, cursor, statement, params, context, many):
        if "label_log" in statement and "project_member" in statement:
            captured.append((statement, params))
    event.listen(db_engine.sync_engine, "before_cursor_execute", capture)
    try:
        projects = (await wire.request("GET", "/v1/projects")).json()
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", capture)
    locks = {p["id"]: p["modality_locked"] for p in projects}
    assert locks[populated["id"]] and not locks[empty["id"]]
    assert len(captured) == 1
    query, args = captured[0]
    async with db_engine.connect() as connection:
        if pg:
            plan = (await connection.exec_driver_sql("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + query, args)).scalar_one()[0]["Plan"]
            def label_scans(node):
                if node.get("Relation Name") == "label_log":
                    yield node
                for child in node.get("Plans", []):
                    yield from label_scans(child)
            scans = list(label_scans(plan))
            assert len(scans) == 1 and "Index" in scans[0]["Node Type"]
            assert scans[0]["Shared Hit Blocks"] + scans[0]["Shared Read Blocks"] < 50
        else:
            plan_rows = (await connection.exec_driver_sql("EXPLAIN QUERY PLAN " + query, args)).all()
            assert any("SEARCH label_log USING" in row[-1] for row in plan_rows)
