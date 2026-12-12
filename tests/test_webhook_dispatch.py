"""Throughput, endpoint serialization and independent maintenance."""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import func, select

import scheduler
from db.models import Domain, WebhookDelivery, WebhookEndpoint, WebhookEvent
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory

pytestmark = pytest.mark.anyio


async def test_fast_endpoints_progress_during_slow_send_and_maintenance(factory, monkeypatch):
    for name in ("left", "right"):
        await factory.domain(name)
    start = datetime.now(timezone.utc) - timedelta(minutes=1)
    async with factory.sessions.begin() as session:
        for project in await session.scalars(select(Domain)):
            endpoints = [WebhookEndpoint(id=uuid4(), project_id=project.id, url=f"https://hook-{uuid4()}.test",
                         secret_ciphertext=b"fixture", key_version=1, subscribed_events=["webhook.test"],
                         active=True, destination_version=1, created_at=start, updated_at=start) for _ in range(5)]
            session.add_all(endpoints)
            await session.flush()
            for i in range(20):
                at = start + timedelta(seconds=i)
                event = WebhookEvent(id=uuid4(), project_id=project.id, event_type="webhook.test",
                                     transition_key=str(i), schema_version=1, canonical_body=str(i), created_at=at)
                session.add(event)
                await session.flush()
                # The enqueue path copies the event timestamp into the delivery FIFO key.
                session.add_all([WebhookDelivery(endpoint_id=e.id, event_id=event.id, destination_version=1,
                                 state="pending", attempts=0, created_at=at, next_attempt_at=at) for e in endpoints])
    monkeypatch.setattr(scheduler, "AsyncSessionLocal", factory.sessions)
    release, maintenance, fast, slow = (asyncio.Event() for _ in range(4))
    sequences: dict[str, list[int]] = {}
    in_flight: set[str] = set()

    async def send(url, ciphertext, body, version):
        assert url not in in_flight
        in_flight.add(url)
        assert len(in_flight) <= scheduler.WEBHOOK_SEND_LIMIT
        try:
            if not slow.is_set():
                slow.set()
                await release.wait()
            sequences.setdefault(url, []).append(int(body))
            if sum(map(len, sequences.values())) >= 20:
                fast.set()
            return scheduler.DeliveryResult(204, None)
        finally:
            in_flight.remove(url)

    async def maintain():
        maintenance.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(scheduler, "_send_webhook", send)
    monkeypatch.setattr(scheduler, "_maintenance_loop", maintain)
    async with asyncio.timeout(75):
        task = asyncio.create_task(scheduler.scheduler_loop())
        try:
            await maintenance.wait()
            await slow.wait()
            await fast.wait()
            release.set()
            while True:
                async with factory.sessions() as session:
                    count = await session.scalar(select(func.count()).select_from(WebhookDelivery)
                                                 .where(WebhookDelivery.state == "delivered"))
                if count == 200:
                    break
                await asyncio.sleep(.1)
        finally:
            release.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert len(sequences) == 10
    for endpoint_url, items in sequences.items():
        assert items == list(range(20)), endpoint_url
