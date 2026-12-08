"""Restore admission, bounded retention and startup regression checks."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import shutil
import sqlite3
from uuid import uuid4

import pytest
from sqlalchemy import event, func, insert, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

import labeling_router
from db import migrate, tenant_erasure, withdrawal
from db.models import Domain, LabelContent, LabelLog, ProjectRequest, SignupChallenge
from db.retention_cleanup import PAGE, purge_challenges
from tests.harness.conftest import anyio_backend, db_engine, factory, wire
from tests.harness.fixtures.pg_schema import database

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("kind", ["withdrawal", "erasure"])
async def test_stale_journal_refused(tmp_path, monkeypatch, kind):
    journal = tmp_path / "journal.sqlite"
    old = tmp_path / "old.sqlite"
    now = datetime.now(timezone.utc)
    if kind == "withdrawal":
        withdrawal.initialize(journal)
        shutil.copyfile(journal, old)
        withdrawal.record(journal, uuid4(), now)
        verify = lambda: withdrawal._open(journal)
    else:
        monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(journal))
        tenant_erasure.initialize_journal()
        shutil.copyfile(journal, old)
        tenant_erasure._record("tenant", "case", now)
        verify = tenant_erasure._open_journal
    with closing(verify()):
        pass
    shutil.copyfile(old, journal)
    with pytest.raises(sqlite3.OperationalError, match="checkpoint|high-water"):
        verify()


async def test_deadline_index_serves_legacy_journal(tmp_path, monkeypatch):
    import hashlib
    path = tmp_path / "legacy.sqlite"
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(path))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(tenant_erasure._CREATE_JOURNAL_TABLE)
        db.execute("INSERT INTO tenant_erasures VALUES ('original','one','2026-01-01T00:00:00+00:00')")
    tenant_erasure.initialize_journal(trusted_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    assert tenant_erasure._record("one", "later", datetime.now(timezone.utc)).month == 1
    with closing(sqlite3.connect(path)) as db:
        plan = db.execute("EXPLAIN QUERY PLAN SELECT min(received_at) FROM tenant_erasures WHERE tenant_id='one'")
        assert "erasure_deadline" in str(plan.fetchall())


async def test_scrub_pages_exclude_inline_media_and_skip_completed(db_engine, factory, tmp_path, monkeypatch):
    domain_id = await factory.domain()
    count = 135
    now = datetime.now(timezone.utc)
    journal = tmp_path / "withdrawal.sqlite"
    withdrawal.initialize(journal)
    async with factory.sessions.begin() as session:
        project = (await session.scalars(select(Domain).where(Domain.domain_id == domain_id))).one()
        ids = [uuid4() for _ in range(count)]
        await session.execute(insert(LabelLog), [dict(id=i, domain_id=domain_id, tenant_id=project.tenant_id,
            label_id=str(i), factors_json={}) for i in ids])
        await session.execute(insert(LabelContent), [dict(label_log_id=i, content_type="text_ner",
            image_url="data:"+"X"*65536, spans_json=[dict(start=0,end=1,label="A",text="x")]) for i in ids])
        pid = project.id
    withdrawal.record(journal, pid, now)
    queries = []
    def capture(conn, cursor, statement, params, ctx, many):
        if statement.lstrip().upper().startswith("SELECT") and "FROM label_content" in statement:
            queries.append(statement)
    event.listen(db_engine.sync_engine, "before_cursor_execute", capture)
    try:
        import tracemalloc
        tracemalloc.start()
        try:
            await withdrawal.reconcile(db_engine, journal)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert peak < 4 * 1024 * 1024  # Seed contains over 8 MiB of inline media.
        assert len(queries) >= 3 and all("LIMIT" in q and "image_url" not in q for q in queries)
        queries.clear()
        await withdrawal.reconcile(db_engine, journal)
        assert not queries
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", capture)
    async with factory.sessions() as session:
        assert await session.scalar(select(func.count(LabelContent.image_url))) == 0
        assert all(v == [dict(start=0,end=1,label="A")] for v in await session.scalars(select(LabelContent.spans_json)))


async def test_current_revision_skips_schema_work(tmp_path, monkeypatch):
    async with database(tmp_path, False, initialize=False) as engine:
        monkeypatch.setattr(migrate, "engine", engine)
        await migrate.migrate()
        statements = []
        def observe(c, cur, sql, params, ctx, many):
            statements.append(sql.lower())
        event.listen(engine.sync_engine, "before_cursor_execute", observe)
        async with engine.begin() as reader:
            await reader.exec_driver_sql("SELECT 1 FROM label_log")
            await migrate.migrate()
        assert not any("alter table" in sql or "group by domain_id" in sql for sql in statements)


async def test_rebuild_preserves_all_children(tmp_path):
    from tests.harness.fixtures.factory import Factory
    from db.models import Prediction, RetainedText
    async with database(tmp_path, True) as engine:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        service = Factory(sessions)
        await service.domain()
        await service.label()
        async with sessions.begin() as s:
            row = (await s.scalars(select(LabelLog))).one()
            project = (await s.scalars(select(Domain))).one()
            now = datetime.now(timezone.utc)
            s.add(RetainedText(label_log_id=row.id, text="saved", created_at=now, expires_at=now))
            s.add(LabelContent(label_log_id=row.id, content_type="text_ner", spans_json=[], tags_json=[]))
            s.add(Prediction(project_id=project.id, original_label_log_id=row.id, current_label_log_id=row.id,
                source="seed", model_version="v1", original_content={"k":"v"}, original_category="A",
                model_confidence=.5, dlj_confidence=.5, tier="SHADOW", recommendation="x",
                gate_snapshot={}, decision_reason="test", state="pending", imported_at=now))
        async with engine.begin() as conn:
            await conn.run_sync(migrate._rebuild_sqlite_label_log)
            assert not (await conn.exec_driver_sql("PRAGMA foreign_key_check")).all()
        async with sessions() as s:
            assert await s.scalar(select(RetainedText.text)) == "saved"
            assert await s.scalar(select(Prediction.original_content)) == {"k":"v"}
            assert await s.scalar(select(LabelContent.label_log_id)) == row.id


async def test_challenge_cleanup_is_bounded(db_engine):
    sessions = async_sessionmaker(db_engine)
    now = datetime.now(timezone.utc)
    async with sessions.begin() as s:
        await s.execute(insert(SignupChallenge), [
            dict(token_digest=f"{i:064x}", requested_name="name", email="former@example.test",
                 expires_at=now-timedelta(hours=1)) for i in range(PAGE+3)])
        s.add(SignupChallenge(token_digest="live", email="live@example.test", expires_at=now+timedelta(hours=1)))
    async with sessions.begin() as s:
        await purge_challenges(s, now)
        assert await s.scalar(select(func.count()).select_from(SignupChallenge)) == 4
        await purge_challenges(s, now)
        assert list(await s.scalars(select(SignupChallenge.token_digest))) == ["live"]


@pytest.mark.parametrize("prediction", [False, True])
async def test_expired_request_key_accepts_new_entities(wire, prediction):
    await wire.factory.domain()
    path = "/v1/projects/demo/" + ("predictions" if prediction else "labels/batch")
    item: dict[str, object] = dict(label_id="first", category="A", factors={"quality":.8,"difficulty":.2})
    if prediction:
        item.update(source="model", model_version="v1", model_confidence=.9, annotator_id="rater")
    payload = dict(request_key="same", items=[item])
    status = 201 if prediction else 200
    first = await wire.request("POST", path, json=payload, status=status)
    assert (await wire.request("POST", path, json=payload, status=status)).json() == first.json()
    async with wire.factory.sessions.begin() as s:
        await s.execute(update(ProjectRequest).values(expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
    item["label_id"] = "second"
    second = await wire.request("POST", path, json=payload, status=status)
    assert second.json() != first.json()
    async with wire.factory.sessions() as s:
        assert await s.scalar(select(func.count()).select_from(LabelLog)) == 2
        assert await s.scalar(select(ProjectRequest.result_json)) == second.json()


async def test_export_capacity_spans_projects(db_engine, factory, monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(labeling_router, "EXPORT_GLOBAL_LIMIT", 1)
    await factory.domain("first")
    await factory.domain("second")
    async with factory.sessions() as s:
        one, two = (await s.scalars(select(Domain.id))).all()
        await labeling_router._claim_export_slot(s, one)
        with pytest.raises(HTTPException) as blocked:
            await labeling_router._claim_export_slot(s, two)
        assert blocked.value.status_code == 429


async def test_stalled_retained_send_releases_withdrawal_fence(wire, monkeypatch):
    import asyncio
    from db.models import ApiKey, ProjectExportSlot
    from tests.test_content_consent import project_id, batch
    await wire.factory.domain()
    pid = await project_id(wire)
    await wire.request("PATCH", f"/v1/projects/{pid}/consent", json={"content_consent":True})
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true", json=batch("retained"))
    async with wire.factory.sessions() as session:
        session.info["actor_key_id"] = (await session.scalars(select(ApiKey.id))).one()
        session.info["tenant_id"] = wire.factory.tenant
        response = await labeling_router.export_project("demo", wire.factory.tenant, session,
                                                        category=None, annotator=None)
    monkeypatch.setattr(labeling_router, "EXPORT_SEND_TIMEOUT", .2)
    entered = asyncio.Event()
    chunks = []
    async def send(message):
        if message.get("body"):
            chunks.append(message)
            entered.set()
            await asyncio.Event().wait()
    async def receive():
        await asyncio.Event().wait()
    streaming = asyncio.create_task(response({"type":"http", "asgi":{"spec_version":"2.4"}}, receive, send))
    await asyncio.wait_for(entered.wait(), 3)
    await asyncio.wait_for(wire.request("DELETE", f"/v1/projects/{pid}/consent"), 4)
    from starlette.requests import ClientDisconnect
    with pytest.raises(ClientDisconnect) as stalled:
        await streaming
    assert isinstance(stalled.value.__context__, TimeoutError)
    assert len(chunks) == 1
    async with wire.factory.sessions() as s:
        assert await s.scalar(select(func.count(ProjectExportSlot.lease_token))) == 0


async def test_foreign_or_empty_file_cannot_replace_provisioned_journal(tmp_path):
    path = tmp_path / "withdraw.sqlite"
    other = tmp_path / "other.sqlite"
    withdrawal.initialize(path)
    withdrawal.initialize(other)
    shutil.copyfile(other, path)
    with pytest.raises(sqlite3.OperationalError):
        withdrawal._open(path)
    path.write_bytes(b"")
    with pytest.raises(sqlite3.OperationalError):
        withdrawal._open(path)


async def test_interrupted_replay_resumes_at_unscrubbed_project(db_engine, factory, tmp_path, monkeypatch):
    journal = tmp_path / "withdrawals.sqlite"
    withdrawal.initialize(journal)
    for name in ("one", "two"):
        await factory.domain(name)
    async with factory.sessions() as session:
        ids = list(await session.scalars(select(Domain.id).order_by(Domain.id)))
    for pid in ids:
        withdrawal.record(journal, pid, datetime.now(timezone.utc))

    calls = []
    original = withdrawal.scrub
    async def interrupted(session, project, at):
        calls.append(project.id)
        result = await original(session, project, at)
        if project.id == ids[1]:
            raise RuntimeError("fixture interruption")
        return result

    monkeypatch.setattr(withdrawal, "PAGE_SIZE", 1)
    monkeypatch.setattr(withdrawal, "scrub", interrupted)
    with pytest.raises(RuntimeError, match="fixture interruption"):
        await withdrawal.reconcile(db_engine, journal)
    assert calls == ids
    async with factory.sessions() as session:
        versions = list(await session.scalars(select(Domain.withdrawal_scrub_version).order_by(Domain.id)))
        assert versions == [withdrawal.SCRUB_VERSION, 0]
    monkeypatch.setattr(withdrawal, "scrub", original)
    await withdrawal.reconcile(db_engine, journal)
    async with factory.sessions() as session:
        assert list(await session.scalars(select(Domain.withdrawal_scrub_version))) == [withdrawal.SCRUB_VERSION] * 2
