"""Scoring batch errors, retention intent, revisions, and connector admission."""
import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, insert, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm.exc import StaleDataError

import label_studio
import labeling_router
from db.models import ApiKey, Domain, LabelLog, RetainedText
from safety.preprocessor import aliases_for_session
from safety.rotate_alias_keys import rotate
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire
from tests.harness.contracts.test_connector import HEADERS, TASK
from tests.test_content_consent import batch, project_id

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("retain", [False, True])
async def test_replay_preserves_retention_intent(wire, retain):
    await wire.factory.domain()
    project = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{project}/consent", json={"content_consent": True})
    path = f"/v1/projects/{project}/upload?include_text="
    payload = batch("bound")
    await wire.request("POST", path + str(retain).lower(), json=payload)
    async with wire.factory.sessions() as session:
        original = await session.scalar(select(RetainedText.expires_at))
    await wire.request("POST", path + str(not retain).lower(), json=payload, status=409)
    async with wire.factory.sessions() as session:
        assert (original is not None) == retain
        assert await session.scalar(select(RetainedText.expires_at)) == original


@pytest.mark.parametrize("exc,status", [(StaleDataError("private"), 409),
    (OperationalError("private", {}, RuntimeError("private")), 503)])
async def test_compatibility_error_rolls_back_first_item(wire, monkeypatch, exc, status):
    await wire.factory.domain()
    ingest = labeling_router._ingest
    async def fail_second(session, domain, item, *args, **kwargs):
        if item.label_id == "second":
            raise exc
        return await ingest(session, domain, item, *args, **kwargs)
    monkeypatch.setattr(labeling_router, "_ingest", fail_second)
    items = [batch(label)["items"][0] for label in ("first", "second")]
    response = await wire.request("POST", "/v1/labels/ingest/batch", status=status,
                                  json={"domain_id": "demo", "items": items})
    assert response.json()["detail"]["item_index"] == 1 and "private" not in response.text
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(LabelLog)) == 0
        assert await session.scalar(select(ApiKey.labels_today)) == 0


async def test_connector_limit_retries_and_timeout(wire, monkeypatch):
    path = "/v1/label-studio/predict"
    limit = label_studio.MAX_PREDICTION_TASKS
    tasks = [{**TASK, "id": "same"} for _ in range(limit)]
    await wire.request("POST", path, headers=HEADERS, json={"project": "p", "tasks": tasks + [TASK]}, status=413)
    first = await wire.request("POST", path, headers=HEADERS, json={"project": "p", "tasks": tasks})
    assert len(first.json()["results"]) == limit
    await wire.request("POST", path, headers=HEADERS, json={"project": "p", "tasks": tasks[:1]})
    ingest = label_studio._ingest
    inserted = asyncio.Event()
    async def stall(*args, **kwargs):
        result = await ingest(*args, **kwargs)
        inserted.set()
        await asyncio.sleep(10)
        return result
    monkeypatch.setattr(label_studio, "_ingest", stall)
    monkeypatch.setattr(label_studio, "PREDICTION_DB_SECONDS", 3)
    await wire.request("POST", path, headers=HEADERS, json={"project": "p", "tasks": [TASK]}, status=503)
    assert inserted.is_set()
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(LabelLog)) == 1
        assert await session.scalar(select(ApiKey.labels_today)) == 1


async def test_alias_rotation_preserves_names(factory, monkeypatch):
    monkeypatch.setenv("DLJ_ANNOTATOR_SALT_KEY", "old")
    async with factory.sessions.begin() as session:
        original = (await aliases_for_session(session, factory.tenant, ["name"])).alias("name")
    monkeypatch.setenv("DLJ_ANNOTATOR_SALT_KEY", "new")
    monkeypatch.setenv("DLJ_ANNOTATOR_PREVIOUS_KEYS", json.dumps(["old"]))
    async with factory.sessions.begin() as session:
        result = await aliases_for_session(session, factory.tenant, ["name", "second"])
        assert result.alias("name") == original and result.alias("second") != original
    assert await rotate(factory.sessions) == 1
    monkeypatch.delenv("DLJ_ANNOTATOR_PREVIOUS_KEYS")
    async with factory.sessions.begin() as session:
        assert (await aliases_for_session(session, factory.tenant, ["name"])).alias("name") == original


@pytest.mark.parametrize("n", [32, 512])
async def test_revision_heads_and_evidence_plan(factory, db_engine, n):
    scoped = await factory.domain()
    at = datetime.now(timezone.utc)
    async with factory.sessions.begin() as session:
        session.info["tenant_id"] = factory.tenant
        await session.execute(insert(LabelLog), [
            dict(tenant_id=factory.tenant, domain_id=scoped, label_id=str(i), category="A",
                 factors_json={}, superseded_by=str(i+1) if i+1 < n else None,
                 verified_outcome=True, verified_at=at) for i in range(n)])
        sql = []
        def observe(conn, cursor, statement, params, context, many):
            sql.append(statement)
        event.listen(db_engine.sync_engine, "before_cursor_execute", observe)
        try:
            row = await labeling_router._current_label(session, "demo", "0", factory.tenant)
        finally:
            event.remove(db_engine.sync_engine, "before_cursor_execute", observe)
        assert len(sql) == 1 and row.label_id == str(n-1)
        assert await session.scalar(text("SELECT count(*) FROM dlj_evidence")) == 1
        if db_engine.dialect.name == "postgresql":
            plan = await session.scalar(text("EXPLAIN (ANALYZE, FORMAT JSON) SELECT observations "
                "FROM dlj_evidence_total WHERE domain_id=:d AND tenant_id=:t AND category='A' AND scope=''"),
                {"d": scoped, "t": factory.tenant})
            assert plan[0]["Plan"]["Actual Rows"] == 1 and "Recursive Union" not in str(plan)
        for target in ("0", "missing"):
            row.superseded_by = target
            await session.flush()
            with pytest.raises(HTTPException) as failure:
                await labeling_router._current_label(session, "demo", "0", factory.tenant)
            assert failure.value.status_code == 409


@pytest.mark.parametrize("field,value", [("tags", ["undeclared"]),
    ("spans", [{"start": 0, "end": 1, "label": "undeclared"}])])
async def test_relabel_rejects_unknown_vocabulary(wire, field, value):
    await wire.factory.domain()
    await wire.factory.label()
    async with wire.factory.sessions() as session:
        original = await session.scalar(select(LabelLog.id))
    await wire.request("POST", "/v1/projects/demo/labels/items/L1/relabel", status=422,
        json={"category": "B", "idempotency_token": str(original), field: value})
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(LabelLog)) == 1
    valid: object
    if field == "tags":
        valid = ["A"]
    else:
        valid = [{"start": 0, "end": 1, "label": "A"}]
    await wire.request("POST", "/v1/projects/demo/labels/items/L1/relabel",
        json={"category": "B", "idempotency_token": str(original), field: valid})
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(LabelLog)) == 2


async def test_bulk_custom_replacement(wire):
    await wire.factory.domain()
    async with wire.factory.sessions.begin() as session:
        domain = (await session.scalars(select(Domain))).one()
        domain.config_json = {**domain.config_json, "actions": ["hold", "release"]}
    await wire.factory.label()
    path = "/v1/projects/demo/labels/bulk-verify"
    payload = {"label_ids": ["L1"], "action": "reject", "outcome": False}
    await wire.request("POST", path, json=payload, status=422)
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(ApiKey.labels_today)) == 0
        recommended = await session.scalar(select(LabelLog.recommended_action))
    replacement = "hold" if recommended == "release" else "release"
    await wire.request("POST", path, json={**payload, "replacement_action": replacement})
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(LabelLog.actual_action)) == replacement


@pytest.mark.parametrize("prediction", [False, True])
async def test_score_batch_reads_gate_snapshot_once(wire, db_engine, prediction):
    await wire.factory.domain()
    items = [batch(str(i))["items"][0] for i in range(3)]
    if prediction:
        for item in items:
            item.update(source="model", model_version="v1", model_confidence=.9)
    path = "/v1/projects/demo/predictions" if prediction else "/v1/labels/ingest/batch"
    body = {"items": items, **({"request_key": "snapshot"} if prediction else {"domain_id": "demo"})}
    reads = []
    def capture(conn, cursor, statement, params, context, many):
        if "FROM dlj_evidence_total t" in statement:
            reads.append(statement)
    event.listen(db_engine.sync_engine, "before_cursor_execute", capture)
    try:
        await wire.request("POST", path, json=body, status=201 if prediction else 200)
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", capture)
    assert len(reads) == 1
