"""Collection deadlines across policy changes, revisions and maintenance batches."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, select

import projects_router
from db import content_retention
from db.content_retention import utc
from db.models import Domain, LabelLog, RetainedText
from tests.harness.conftest import asyncpg_backend as anyio_backend, factory, wire
from tests.harness.fixtures.pg_schema import database
from tests.test_content_consent import batch, project_id

pytestmark = pytest.mark.anyio


@pytest.fixture(params=[True, False], ids=["sqlite", "postgres"])
async def db_engine(request, tmp_path):
    async with database(tmp_path, request.param) as engine:
        yield engine


async def set_ttl(wire, identity, days):
    await wire.request("PATCH", f"/v1/projects/{identity}/consent",
                       json={"content_consent": True, "content_ttl_days": days})


async def upload(wire, label):
    await wire.request("POST", "/v1/projects/demo/upload?include_text=true", json=batch(label))


async def lifetimes(wire):
    async with wire.factory.sessions() as session:
        rows = await session.execute(select(
            LabelLog.label_id, RetainedText.created_at, RetainedText.expires_at
        ).join(RetainedText, RetainedText.label_log_id == LabelLog.id))
        return {label: (utc(created), utc(expires)) for label, created, expires in rows}


async def test_deadlines_survive_expansion_and_revision(wire):
    await wire.factory.domain()
    identity = await project_id(wire)
    await set_ttl(wire, identity, 90)
    for label in ("kept", "already-due", "shorter"):
        await upload(wire, label)
    collected = (datetime.now(timezone.utc) - timedelta(days=1)).replace(
        hour=23, minute=59, second=59, microsecond=999999)
    async with wire.factory.sessions.begin() as session:
        rows = await session.execute(select(LabelLog.label_id, RetainedText).join(
            RetainedText, RetainedText.label_log_id == LabelLog.id))
        for label, row in rows:
            row.created_at = collected - timedelta(days=10) if label == "already-due" else collected
            row.expires_at = row.created_at + timedelta(days=1 if label == "shorter" else 90)
    await set_ttl(wire, identity, 3)
    capped = await lifetimes(wire)
    assert capped == {"kept": (collected, collected + timedelta(days=3)),
                      "shorter": (collected, collected + timedelta(days=1))}

    # Simulate a row saved by the old PATCH implementation under the now-short policy.
    async with wire.factory.sessions.begin() as session:
        kept = (await session.scalars(select(RetainedText).join(LabelLog).where(
            LabelLog.label_id == "kept"))).one()
        kept.expires_at = collected + timedelta(days=90)
        original = kept.label_log_id
    await wire.request("POST", f"/v1/projects/{identity}/labels/items/kept/relabel",
                       json={"idempotency_token": str(original), "category": "B"})
    revised = await lifetimes(wire)
    successor, = revised.keys() - capped.keys()
    assert revised[successor] == capped["kept"]
    await upload(wire, "legacy-hidden")
    async with wire.factory.sessions.begin() as session:
        stale = (await session.scalars(select(RetainedText).join(LabelLog).where(
            LabelLog.label_id == "legacy-hidden"))).one()
        stale.created_at = collected - timedelta(days=10)
        stale.expires_at = stale.created_at + timedelta(days=90)
    url = "/v1/projects/demo/labels/legacy-hidden"
    assert (await wire.request("GET", url)).json()["text"] is None
    await set_ttl(wire, identity, 180)
    assert (await wire.request("GET", url)).json()["text"] is None
    await upload(wire, "new")
    final = await lifetimes(wire)
    assert final["kept"] == final[successor] == capped["kept"]
    assert final["shorter"] == capped["shorter"]
    assert final["new"][1] - final["new"][0] == timedelta(days=180)
    assert final.keys().isdisjoint({"already-due", "legacy-hidden"})


async def test_hourly_batches_select_only_metadata(wire, db_engine, monkeypatch):
    scoped = await wire.factory.domain()
    other = await wire.factory.domain("no-consent")
    identity = await project_id(wire)
    await set_ttl(wire, identity, 2)
    now = datetime.now(timezone.utc)
    async with wire.factory.sessions.begin() as session:
        other_id = await session.scalar(select(Domain.id).where(Domain.domain_id == other))
        for i, domain in enumerate([scoped] * 6 + [other] * 2):
            row = LabelLog(domain_id=domain, tenant_id=wire.factory.tenant, label_id=str(i), factors_json={})
            session.add(row)
            await session.flush()
            created = now if i != 4 else now - timedelta(days=3)
            expires = now + timedelta(days=90) if i >= 4 else now - timedelta(seconds=1)
            session.add(RetainedText(label_log_id=row.id, text="synthetic body",
                                     created_at=created, expires_at=expires))
    statements = []
    def captured(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.lower())
    monkeypatch.setattr(content_retention, "PURGE_BATCH_SIZE", 2)
    event.listen(db_engine.sync_engine, "before_cursor_execute", captured)
    try:
        assert await content_retention.run_purge() == {identity: 5, str(other_id): 2}
        assert await content_retention.run_purge() == {}
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", captured)
    assert all("retained_text.text" not in sql and "select *" not in sql for sql in statements)
    assert sum(sql.startswith("delete from retained_text") for sql in statements) == 4
    assert set(await lifetimes(wire)) == {"5"}


async def test_upload_waiting_for_policy_commit_uses_new_deadline(wire, db_engine, monkeypatch):
    await wire.factory.domain()
    identity = await project_id(wire)
    await set_ttl(wire, identity, 90)
    await upload(wire, "before")
    capped, release, upload_at_lock = asyncio.Event(), asyncio.Event(), asyncio.Event()
    cap = projects_router.cap_retained_lifetimes

    async def pause_after_cap(*args):
        await cap(*args)
        capped.set()
        await asyncio.wait_for(release.wait(), 10)

    def observe_upload(conn, cursor, statement, parameters, context, many):
        sql = statement.lower()
        if (("from domains" in sql and "for update" in sql) or
                (db_engine.dialect.name == "sqlite" and "tenant_guard" in sql)):
            upload_at_lock.set()

    monkeypatch.setattr(projects_router, "cap_retained_lifetimes", pause_after_cap)
    change = asyncio.create_task(set_ttl(wire, identity, 2))
    await asyncio.wait_for(capped.wait(), 10)
    event.listen(db_engine.sync_engine, "before_cursor_execute", observe_upload)
    collecting = asyncio.create_task(upload(wire, "during"))
    try:
        await asyncio.wait_for(upload_at_lock.wait(), 5)
        assert not collecting.done()
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", observe_upload)
        release.set()
        await asyncio.gather(change, collecting)
    await set_ttl(wire, identity, 90)
    stored = await lifetimes(wire)
    assert set(stored) == {"before", "during"}
    assert all(expires - created == timedelta(days=2) for created, expires in stored.values())
