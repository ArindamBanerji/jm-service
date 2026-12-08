"""Reference replay, indexed gate reads, and commit-time payer fencing."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, func, insert, select, text

from db import repository, tenant_erasure
from db.models import ApiKey, LabelLog
from db.tenant_lock import lock_tenant
from jm_core import ConservationState
from labeling_router import _category_stats
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire

pytestmark = pytest.mark.anyio


async def test_gate_windows_match_replay_after_correction(factory, db_engine):
    scoped = await factory.domain()
    outcomes = [i % 4 != 0 for i in range(400)] + [True] * 9300 + [False] * 300
    start = datetime.now(timezone.utc) - timedelta(days=1)
    async with factory.sessions.begin() as session:
        session.info["tenant_id"] = factory.tenant
        for index in range(0, len(outcomes), 500):
            await session.execute(insert(LabelLog), [
                dict(tenant_id=factory.tenant, domain_id=scoped, category="A", label_id=str(i),
                     factors_json={}, verified_at=start + timedelta(seconds=i), verified_outcome=outcomes[i])
                for i in range(index, index + 500)])
        # Replace an early correct observation with a late incorrect observation.
        prior = (await session.scalars(select(LabelLog).where(LabelLog.label_id == "1"))).one()
        prior.superseded_by = "changed"
        session.add(LabelLog(tenant_id=factory.tenant, domain_id=scoped, category="A", label_id="changed",
                             factors_json={}, verified_at=datetime.now(timezone.utc), verified_outcome=False))
        await session.flush()
        expected = outcomes[:1] + outcomes[2:] + [False]
        gate = ConservationState()
        for outcome in expected:
            gate.update(outcome, "A")
        if db_engine.dialect.name == "postgresql":
            await session.execute(text("ANALYZE dlj_evidence"))
        sql = []
        def observe(conn, cursor, statement, parameters, context, many):
            sql.append((statement, parameters))
        event.listen(db_engine.sync_engine, "before_cursor_execute", observe)
        try:
            stats = (await _category_stats(session, scoped, ["A"]))["A"]
        finally:
            event.remove(db_engine.sync_engine, "before_cursor_execute", observe)
        assert stats["verified_count"] == len(expected)
        assert stats["accuracy"] == sum(expected) / len(expected)
        assert stats["rolling_accuracy"] == sum(expected[-50:]) / 50
        assert (stats["conservation_gate_pass"], stats["conservation_reason"]) == gate.check_gate(1)
        statement, parameters = sql[0]
        assert len(sql) == 1 and "label_log" not in statement and "LIMIT" in statement
        if db_engine.dialect.name == "postgresql":
            connection = await session.connection()
            plan = (await connection.exec_driver_sql("EXPLAIN (ANALYZE, FORMAT JSON) " + statement,
                                                       parameters)).scalar_one()
            assert str(plan).count("dlj_evidence_order") >= 2


@pytest.mark.parametrize("change_state", [True, False])
async def test_independent_projects_and_generation_fence(wire, db_engine, monkeypatch, change_state):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("Independent concurrent writers require PostgreSQL")
    for name in ("left", "right"):
        await wire.factory.domain(name)
    async with wire.factory.sessions.begin() as session:
        await lock_tenant(session, wire.factory.tenant)
    arrived, resume = asyncio.Event(), asyncio.Event()
    score = repository.score_and_persist
    async def pause(*args, **kwargs):
        result = await score(*args, **kwargs)
        if args[3] == "waiting":
            arrived.set()
            await resume.wait()
        return result
    monkeypatch.setattr(repository, "score_and_persist", pause)
    async def send(project, label):
        return await wire.client.post("/v1/labels/ingest", json={"domain_id": project, "label_id": label,
            "category": "A", "factors": {"quality": .8, "difficulty": .2}})
    waiting = asyncio.create_task(send("left", "waiting"))
    try:
        await asyncio.wait_for(arrived.wait(), 10)
        assert (await asyncio.wait_for(send("right", "committed"), 10)).status_code == 200
        if change_state:
            async with wire.factory.sessions.begin() as session:
                await lock_tenant(session, wire.factory.tenant)
                payer = (await session.scalars(select(ApiKey).with_for_update())).one()
                payer.subscription_state = "cancelled"
                payer.state_version += 1
    finally:
        resume.set()
    assert (await waiting).status_code == (409 if change_state else 200)
    async with wire.factory.sessions() as session:
        expected = 1 if change_state else 2
        assert await session.scalar(select(ApiKey.labels_today)) == expected
        assert await session.scalar(select(func.count()).select_from(LabelLog)) == expected


async def test_inflight_score_yields_to_erasure(wire, db_engine, monkeypatch):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("Concurrent erasure fence requires PostgreSQL")
    tenant = wire.factory.tenant
    await wire.factory.domain()
    async with wire.factory.sessions.begin() as session:
        await lock_tenant(session, tenant)
    scored, deleting, resume = asyncio.Event(), asyncio.Event(), asyncio.Event()
    score = repository.score_and_persist
    async def pause(*args, **kwargs):
        result = await score(*args, **kwargs)
        scored.set()
        await resume.wait()
        return result
    async def erase():
        async with wire.factory.sessions.begin() as session:
            keys = await tenant_erasure._locked_keys(session, tenant)
            deleting.set()
            await tenant_erasure._erase(session, tenant, keys)
    monkeypatch.setattr(repository, "score_and_persist", pause)
    writer = asyncio.create_task(wire.client.post("/v1/projects/demo/labels/batch", json={
        "request_key": "late-import", "items": [{"label_id": "late", "category": "A",
            "factors": {"quality": .8, "difficulty": .2}}]}))
    try:
        await asyncio.wait_for(scored.wait(), 10)
        eraser = asyncio.create_task(erase())
        await asyncio.wait_for(deleting.wait(), 10)
    finally:
        resume.set()
    assert (await writer).status_code == 409
    await asyncio.wait_for(eraser, 10)
    async with wire.factory.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(LabelLog)) == 0
        assert await session.scalar(select(ApiKey.is_active)) is False
