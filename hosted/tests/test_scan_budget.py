"""Admission, retry accounting and adapter capacity at the API and database boundaries."""

from __future__ import annotations

import asyncio
from time import monotonic, sleep
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.db.models import brain_jobs as jobs, brain_scan_budget as budgets
from jm_hosted.middleware.errors import RateLimited
from jm_hosted.storage.brain_queue import BrainQueue, reserve_budget
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.timing import server_now
from tests.test_brain_engine import (
    owner,
    queue as queue,
    queued_pilot as queued_pilot,
    security_db as security_db,
    submit,
)
from tests.test_expertise_scan import Pilot


def test_duplicate_scan_returns_existing_id(queued_pilot: Pilot) -> None:
    p = queued_pilot
    key = str(uuid4())
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda k: submit(p, p.body(), k), [key, str(uuid4())]))
    assert all(r.status_code in (200, 202) for r in results)
    assert results[0].json()["scan_id"] == results[1].json()["scan_id"]
    assert submit(p, p.body(p.row(0.7)), key).status_code == 409
    assert submit(p, p.body(p.row(0.7))).status_code == 409
    assert p.d.url
    db = create_engine(p.d.url)
    with db.connect() as c:
        assert c.execute(select(budgets.c.used)).scalar_one() == 1
        assert len(c.execute(select(jobs.c.id).filter_by(job_type="scan")).all()) == 1
    db.dispose()


def test_different_source_creates_new_scan(queued_pilot: Pilot) -> None:
    p = queued_pilot
    first = p.scan()
    second = p.scan({**p.body(p.row(0.7)), "source_version": 2})
    assert first["scan_id"] != second["scan_id"] and second["source_version"] == 2


@pytest.mark.asyncio
async def test_budget_reservation_blocks_over_limit(security_db: tuple[str, str, str]) -> None:
    url, schema, _ = security_db
    pg = BrainQueue(
        PostgresStore(
            url, engine=create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
        )
    )
    try:
        tid = await owner(pg)

        async def reserve() -> bool:
            try:
                async with pg.write() as s:
                    await reserve_budget(s, tid, server_now().date().replace(day=1), "starter")
                return True
            except RateLimited:
                return False

        assert sum(await asyncio.gather(*(reserve() for _ in range(8)))) == 5
    finally:
        await pg.store.close()


def test_budget_released_on_extraction_failure(queued_pilot: Pilot) -> None:
    p = queued_pilot
    portal = p.d.client.portal
    assert portal and p.d.url
    engine = p.d.state.brain_engine
    portal.call(engine.stop)
    response = submit(p, p.body())
    assert response.status_code == 202
    # Change calibration after reservation. Dispatch must reauthorize and refund.
    p.bundle["version"] = "changed"
    portal.call(engine.start)
    db = create_engine(p.d.url)
    try:
        deadline = monotonic() + 8
        while monotonic() < deadline:
            with db.connect() as connection:
                status = connection.scalar(select(jobs.c.status).filter_by(id=response.json()["scan_id"]))
                if status == "failed":
                    assert connection.scalar(select(budgets.c.used)) == 0
                    break
            sleep(0.05)
        else:
            pytest.fail("Worker did not reject the stale scan")
    finally:
        db.dispose()


def test_free_tier_zero_scans(queued_pilot: Pilot) -> None:
    p = queued_pilot
    from tests.ops_helpers import set_plan
    del p.d.state.settings.brain_scan_tiers[p.d.tenant]
    set_plan(p.d.client, p.d.tenant, "free")
    denied = submit(p, p.body())
    assert denied.status_code == 403
    assert denied.json()["detail"]["error"] == "tier_required"
    assert not p.stored()


def test_starter_tier_five_scans(queued_pilot: Pilot) -> None:
    p = queued_pilot
    p.d.state.settings.brain_scan_tiers[p.d.tenant] = "starter"
    for version in range(1, 6):
        assert submit(p, {**p.body(), "source_version": version}).status_code in (200, 202)
    assert submit(p, {**p.body(), "source_version": 6}).status_code == 429
    assert len(p.stored()) == 5


@pytest.mark.asyncio
async def test_pro_tier_hundred_scans(queue: BrainQueue) -> None:
    tid = await owner(queue)
    month = server_now().date().replace(day=1)
    async with queue.write() as s:
        for _ in range(100):
            await reserve_budget(s, tid, month, "pro")
    with pytest.raises(RateLimited):
        async with queue.write() as s:
            await reserve_budget(s, tid, month, "pro")
    async with queue.write() as s:
        await reserve_budget(s, tid, (month + timedelta(days=32)).replace(day=1), "pro")


@pytest.mark.asyncio
async def test_adapter_rate_limit_enforced(queue: BrainQueue) -> None:
    tid = await owner(queue)
    async with queue.write() as s:
        for kind, count in (("llm", 11), ("webhook", 6), ("deterministic", 2)):
            for _ in range(count):
                jid = str(uuid4())
                await queue.insert_job(
                    s, tid, "scan", jid, 3, 1, scan_id=jid, source_hash="a" * 64, adapter=kind
                )
    active: list[dict[str, Any]] = []
    while (job := await queue.claim(32, 32)) is not None:
        active.append(job)
    assert [sum(j["adapter"] == k for j in active) for k in ("llm", "webhook", "deterministic")] == [10, 5, 2]
    async with queue.write() as s:
        assert await queue.finish(s, next(j for j in active if j["adapter"] == "webhook"), 60)
    next_job = await queue.claim(32, 32)
    assert next_job and next_job["adapter"] == "webhook"
