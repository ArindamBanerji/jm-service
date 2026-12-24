"""Queue contract, including independent PostgreSQL connections and fenced recovery."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any
from threading import Event
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.engine import make_url

from jm_hosted.brain_engine import BrainEngine
from jm_hosted.db.models import (
    api_keys,
    brain_jobs as jobs,
    brain_jobs_archive as archive,
    brain_sources,
    tenants,
)
from jm_hosted.main import create_app
from jm_hosted.storage.brain_queue import BrainQueue, InMemoryJobQueue, Job
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.timing import server_now
from tests.ops_helpers import set_plan
from tests.p3_helpers import isolated_app, tenant
from tests.test_security import security_db as security_db
from tests.test_expertise_policy import Desk
from tests.test_expertise_scan import Pilot, configure_pilot


@pytest_asyncio.fixture
async def queue() -> AsyncIterator[InMemoryJobQueue]:
    q = InMemoryJobQueue()
    await q.initialize()
    try:
        yield q
    finally:
        await q.store.close()


async def owner(q: BrainQueue) -> str:
    tid = str(uuid4())
    async with q.write() as session:
        await session.execute(insert(tenants).values(id=tid, email=tid + "@example.test"))
    return tid


async def queued(q: BrainQueue, tid: str, *, priority: int = 5, attempts: int = 3) -> str:
    return await q.enqueue(
        tid, "cleanup_stale_hints", dedup_key=str(uuid4()), priority=priority, max_attempts=attempts
    )


async def claimed(q: BrainQueue) -> Job:
    job = await q.claim(3, 1)
    assert job is not None
    return job


async def read_job(q: BrainQueue, job_id: str) -> Job:
    async with q.write() as session:
        return dict((await session.execute(select(jobs).filter_by(id=job_id))).mappings().one())


@pytest.fixture
def queued_pilot(
    migrated_url: str, api_environment: None, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Pilot]:
    monkeypatch.setenv("BRAIN_ENGINE_ENABLED", "true")
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    with TestClient(create_app()) as client:
        yield build_pilot(client, migrated_url)


@pytest.fixture
def postgres_pilot(security_db: tuple[str, str, str], monkeypatch: pytest.MonkeyPatch) -> Iterator[Pilot]:
    url, schema, _ = security_db
    monkeypatch.setenv("BRAIN_ENGINE_ENABLED", "true")
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    sync_url = (
        make_url(url)
        .set(drivername="postgresql+psycopg2")
        .update_query_dict({"options": "-csearch_path=" + schema})
    )
    with TestClient(isolated_app(url, PostgresStore(url, engine=engine))) as client:
        yield build_pilot(client, sync_url.render_as_string(hide_password=False))


def build_pilot(client: TestClient, migrated_url: str) -> Pilot:
    tid, headers = tenant(client)
    set_plan(client, tid, "business")
    app: Any = client.app
    app.state.entity_feature_tenants.add(tid)
    app.state.settings.brain_scan_tiers[tid] = "pro"
    sid = client.post(
        "/v1/spaces",
        headers=headers,
        json=dict(
            name="intake",
            categories=["claims"],
            actions=["allow", "hold"],
            factors=["risk"],
            oracle_policy="fixture",
        ),
    ).json()["id"]
    eid = client.post(
        "/v1/entities",
        headers=headers,
        json=dict(entity_type="person", space_id=sid, display_name="Subject"),
    ).json()["id"]
    db = create_engine(migrated_url)
    with db.connect() as conn:
        key = str(conn.execute(select(api_keys.c.id).filter_by(tenant_id=tid)).scalar_one())
    db.dispose()
    return configure_pilot(Desk(client, tid, headers, sid, key, eid, migrated_url))


def submit(p: Pilot, source: dict[str, Any], key: str | None = None) -> Any:
    return p.d.client.post(
        p.d.base + "/expertise/scan",
        json=source,
        headers={**p.d.headers, "Idempotency-Key": key or str(uuid4()), "Prefer": "respond-async"},
    )


@pytest.mark.asyncio
async def test_enqueue_and_claim_job(queue: BrainQueue) -> None:
    jid = await queued(queue, await owner(queue))
    job = await claimed(queue)
    assert (job["id"], job["status"], job["attempts"]) == (jid, "running", 1)
    assert job["lease_token"] and job["heartbeat_at"]


@pytest.mark.asyncio
async def test_exactly_once_skip_locked(security_db: tuple[str, str, str]) -> None:
    url, schema, _ = security_db
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    q = BrainQueue(PostgresStore(url, engine=engine))
    try:
        jid = await queued(q, await owner(q))
        results = await asyncio.gather(q.claim(3, 1), BrainQueue(q.store).claim(3, 1))
        assert [r["id"] for r in results if r] == [jid]
    finally:
        await q.store.close()


@pytest.mark.asyncio
async def test_dedup_key_prevents_duplicate(queue: BrainQueue) -> None:
    tid = await owner(queue)
    ids = await asyncio.gather(*(queue.enqueue(tid, "archive_old_jobs", dedup_key="today") for _ in range(3)))
    assert len(set(ids)) == 1
    assert await queue.enqueue(await owner(queue), "archive_old_jobs", dedup_key="today") != ids[0]


@pytest.mark.asyncio
async def test_max_concurrent_per_tenant(queue: BrainQueue) -> None:
    a, b = await owner(queue), await owner(queue)
    for _ in range(2):
        await queued(queue, a, priority=1)
    await queued(queue, b)
    assert (await claimed(queue))["tenant_id"] == a
    assert (await claimed(queue))["tenant_id"] == b
    assert await queue.claim(3, 1) is None


@pytest.mark.asyncio
async def test_priority_ordering(queue: BrainQueue) -> None:
    tid = await owner(queue)
    await queued(queue, tid)
    first = await queued(queue, tid, priority=1)
    assert (await claimed(queue))["id"] == first


@pytest.mark.asyncio
async def test_heartbeat_updates_timestamp(queue: BrainQueue) -> None:
    await queued(queue, await owner(queue))
    job = await claimed(queue)
    assert await queue.heartbeat(job, 60)
    assert (await read_job(queue, job["id"]))["heartbeat_at"] >= job["heartbeat_at"]
    assert not await queue.heartbeat({**job, "lease_token": str(uuid4())}, 60)


@pytest.mark.asyncio
async def test_stale_job_recovery_on_startup(queue: BrainQueue) -> None:
    await queued(queue, await owner(queue))
    old = await claimed(queue)
    async with queue.write() as session:
        await session.execute(update(jobs).values(heartbeat_at=server_now() - timedelta(minutes=2)))
    engine = BrainEngine(FastAPI(), queue)
    await engine.start()
    await engine.stop()
    assert (await read_job(queue, old["id"]))["status"] == "pending"
    async with queue.write() as session:
        assert not await queue.finish(session, old, 60)


@pytest.mark.asyncio
async def test_retry_with_exponential_backoff(queue: BrainQueue) -> None:
    await queued(queue, await owner(queue))
    for wait in (5, 25):
        job = await claimed(queue)
        before = server_now().replace(tzinfo=None)
        await queue.fail(job, 60)
        retry = await read_job(queue, job["id"])
        assert (retry["run_at"] - before).total_seconds() >= wait
        assert await queue.claim(3, 1) is None
        async with queue.write() as session:
            await session.execute(update(jobs).values(run_at=server_now()))


@pytest.mark.asyncio
async def test_max_attempts_then_failed(queue: BrainQueue) -> None:
    await queued(queue, await owner(queue), attempts=1)
    job = await claimed(queue)
    await queue.fail(job, 60)
    assert (await read_job(queue, job["id"]))["status"] == "failed"
    assert await queue.claim(3, 1) is None


@pytest.mark.asyncio
async def test_graceful_shutdown_finishes_running(queue: BrainQueue, monkeypatch: pytest.MonkeyPatch) -> None:
    jid = await queued(queue, await owner(queue))
    engine = BrainEngine(FastAPI(), queue)
    started, allow_finish = asyncio.Event(), asyncio.Event()
    execute = engine._execute

    async def paused(job: Job) -> None:
        started.set()
        await allow_finish.wait()
        await execute(job)

    monkeypatch.setattr(engine, "_execute", paused)
    await engine.start()
    await asyncio.wait_for(started.wait(), 5)
    stop = asyncio.create_task(engine.stop())
    await asyncio.sleep(0)
    assert not stop.done()
    allow_finish.set()
    await stop
    assert (await read_job(queue, jid))["status"] == "done"


def test_source_reference_not_inline(postgres_pilot: Pilot) -> None:
    p = postgres_pilot
    portal = p.d.client.portal
    assert portal and p.d.url
    engine = p.d.state.brain_engine
    portal.call(engine.stop)
    response = submit(p, p.body())
    assert response.status_code == 202, response.text
    jid = response.json()["scan_id"]
    status = p.d.client.get(response.headers["Location"], headers=p.d.headers)
    assert status.status_code == 202 and status.json() == {"scan_id": jid, "status": "queued"}
    db = create_engine(p.d.url)
    with db.connect() as c:
        payload = c.execute(select(jobs.c.payload).filter_by(id=jid)).scalar_one()
        assert set(payload) == {"source_hash", "scan_id"} and payload["scan_id"] == jid
        from jm_hosted.db.models import expertise_scans
        assert c.execute(select(brain_sources.c.envelope).filter_by(id=jid)).scalar_one() == {}
        ciphertext = c.execute(select(expertise_scans.c.payload).filter_by(id=jid)).scalar_one()
        assert p.d.eid not in json.dumps(ciphertext) and ciphertext["ct"]
    portal.call(engine.start)
    preview = p.scan()
    assert preview["scan_id"] == jid and preview["eligible_segments"] == 1
    with db.connect() as c:
        assert c.scalar(select(brain_sources.c.id)) is None
    db.dispose()


def test_erasure_cancels_pending_jobs(queued_pilot: Pilot, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted import brain_scans

    p = queued_pilot
    portal = p.d.client.portal
    assert portal and p.d.url
    engine = p.d.state.brain_engine
    portal.call(engine.stop)
    first = submit(p, p.body())
    second = submit(p, {**p.body(), "source_version": 2})
    assert first.status_code == second.status_code == 202
    computed, resume = Event(), Event()
    prepare = brain_scans.prepare_preview

    async def delayed(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = await prepare(*args, **kwargs)
        computed.set()
        assert await asyncio.to_thread(resume.wait, 10)
        return result

    monkeypatch.setattr(brain_scans, "prepare_preview", delayed)
    portal.call(engine.start)
    try:
        assert computed.wait(5)
        assert p.d.client.delete("/v1/entities/" + p.d.eid, headers=p.d.headers).status_code == 204
    finally:
        resume.set()
        portal.call(engine.stop)
    for response in (first, second):
        assert p.d.client.get(response.headers["Location"], headers=p.d.headers).status_code == 410
    db = create_engine(p.d.url)
    with db.connect() as c:
        assert c.scalar(select(jobs.c.id).filter_by(job_type="scan")) is None
        assert c.scalar(select(brain_sources.c.id)) is None
    db.dispose()


@pytest.mark.asyncio
async def test_archive_moves_old_completed(queue: BrainQueue) -> None:
    tid = await owner(queue)
    jid = await queued(queue, tid)
    job = await claimed(queue)
    async with queue.write() as session:
        assert await queue.finish(session, job, 60)
        await session.execute(update(jobs).values(completed_at=server_now() - timedelta(days=8)))
        await queue.archive(session, tid)
        assert await session.scalar(select(jobs.c.id)) is None
        assert await session.scalar(select(archive.c.id)) == jid
        assert "payload" not in archive.c


@pytest.mark.asyncio
async def test_in_memory_queue_parity(queue: BrainQueue, security_db: tuple[str, str, str]) -> None:
    url, schema, _ = security_db
    pg = BrainQueue(
        PostgresStore(
            url, engine=create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
        )
    )
    try:
        for q in (queue, pg):
            tid = await owner(q)
            jid = await q.enqueue(tid, "archive_old_jobs", dedup_key="day")
            assert await q.enqueue(tid, "archive_old_jobs", dedup_key="day") == jid
            job = await claimed(q)
            async with q.write() as session:
                assert await q.finish(session, job, 60)
                assert not await q.finish(session, job, 60)
            assert (await read_job(q, jid))["status"] == "done"
    finally:
        await pg.store.close()
