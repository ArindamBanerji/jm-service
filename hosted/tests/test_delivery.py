import asyncio
import hashlib
import hmac
import socket
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from jm_hosted import worker
from jm_hosted.db.models import billing_events, deliveries, observations, webhook_configs
from tests.p3_helpers import score, space, tenant


@pytest.fixture
def queued(db_client, monkeypatch):
    store = db_client.app.state.store
    _, headers = tenant(db_client)
    space_id = space(db_client, headers)
    receipt = score(db_client, headers, space_id)
    observation, hook, delivery = (str(uuid4()) for _ in range(3))
    now = datetime.now(timezone.utc)
    key = Fernet.generate_key()
    monkeypatch.setenv("HOOK_ENCRYPTION_KEY", key.decode())

    async def seed():
        async with store.sessions.begin() as session:
            await session.execute(observations.insert().values(id=observation, receipt_id=receipt["receipt_id"],
                evidence_id="fixture", evidence_hash="fixture", observed_at=now, verified_at=now,
                oracle_version="test", verdict="CONFIRM", executed_action="do", resolved_action="do", response={}))
            await session.execute(webhook_configs.insert().values(id=hook, space_id=space_id,
                url="https://callback.example:8443/hook?q=1", events=["CONFIRM"], active=True,
                secret_ciphertext=Fernet(key).encrypt(b"secret")))
            await session.execute(deliveries.insert().values(id=delivery, hook_id=hook, observation_id=observation,
                payload={"ok": True}, due_at=now, state="pending"))
    asyncio.run(seed())
    return store, delivery, now


async def delivery_row(store, delivery):
    async with store.sessions() as session:
        return (await session.execute(select(deliveries).where(deliveries.c.id == delivery))).mappings().one()


def test_retries_all_five_delays_then_dead_letters(queued, monkeypatch):
    store, delivery, now = queued
    sends = []

    async def unavailable(row, timestamp):
        sends.append(timestamp)
        return 503
    monkeypatch.setattr(worker, "_send", unavailable)
    for attempt, delay in enumerate((60, 300, 1800, 7200, 43200), 1):
        assert asyncio.run(worker.deliver_due(store, now=now)) == 0
        row = asyncio.run(delivery_row(store, delivery))
        now += timedelta(seconds=delay)
        assert row["due_at"].replace(tzinfo=timezone.utc) == now
        assert (row["state"], row["attempts"]) == ("pending", attempt)
        asyncio.run(worker.deliver_due(store, now=now - timedelta(microseconds=1)))
        assert len(sends) == attempt
    asyncio.run(worker.deliver_due(store, now=now))
    row = asyncio.run(delivery_row(store, delivery))
    assert (row["state"], row["attempts"], row["lease_until"]) == ("dead_letter", 6, None)


def test_reclaimed_lease_fences_slow_completion(queued, monkeypatch):
    store, delivery, now = queued

    async def race():
        started = asyncio.Event()
        release = asyncio.Event()

        async def send(row, timestamp):
            if not started.is_set():
                started.set()
                await release.wait()
                return 200
            return 503
        monkeypatch.setattr(worker, "_send", send)
        slow = asyncio.create_task(worker.deliver_due(store, now=now))
        await started.wait()
        try:
            assert await worker.deliver_due(store, now=now + timedelta(seconds=1)) == 0
            assert (await delivery_row(store, delivery))["attempts"] == 1
            assert await worker.deliver_due(store, now=now + timedelta(seconds=31)) == 0
        finally:
            release.set()
        assert await slow == 0
        row = await delivery_row(store, delivery)
        assert (row["state"], row["attempts"]) == ("pending", 2)
    asyncio.run(race())


def test_slow_send_leaves_next_delivery_available_to_another_worker(queued, monkeypatch):
    store, first, now = queued
    second = str(uuid4())

    async def drain():
        async with store.sessions.begin() as session:
            row = (await session.execute(select(deliveries, webhook_configs.c.space_id)
                .join(webhook_configs, webhook_configs.c.id == deliveries.c.hook_id)
                .where(deliveries.c.id == first))).mappings().one()
            hook = str(uuid4())
            await session.execute(webhook_configs.insert().values(id=hook, space_id=row["space_id"],
                url="https://other.example", events=["CONFIRM"], active=True, secret_ciphertext=b"fixture"))
            await session.execute(deliveries.insert().values(id=second, hook_id=hook,
                observation_id=row["observation_id"], payload={}, due_at=now + timedelta(seconds=1),
                state="pending"))
        started = asyncio.Event()
        release = asyncio.Event()
        calls = []

        async def send(row, timestamp):
            calls.append(row["id"])
            if row["id"] == first:
                started.set()
                await release.wait()
            return 200
        monkeypatch.setattr(worker, "_send", send)
        at = now + timedelta(seconds=2)
        slow = asyncio.create_task(worker.deliver_due(store, now=at))
        await started.wait()
        try:
            assert (await delivery_row(store, second))["state"] == "pending"
            assert await worker.deliver_due(store, now=at) == 1
        finally:
            release.set()
        assert await slow == 1
        assert calls == [first, second]
    asyncio.run(drain())


@pytest.mark.parametrize("addresses, expected", [
    (["93.184.216.34"], "delivered"), (["93.184.216.34", "127.0.0.1"], "dead_letter"),
])
def test_send_validates_current_dns_and_pins_connection(queued, monkeypatch, addresses, expected):
    store, delivery, now = queued
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (None, None, None, None, (address, 8443)) for address in addresses])
    requests = []

    def capture(request):
        requests.append(request)
        assert str(request.url) == "https://93.184.216.34:8443/hook?q=1"
        assert request.headers["host"] == "callback.example:8443"
        assert request.extensions["sni_hostname"] == "callback.example"
        assert request.headers["x-jm-event-id"] == delivery
        digest = hmac.new(b"secret", now.isoformat().encode() + b"." + request.content, hashlib.sha256).hexdigest()
        assert request.headers["x-jm-signature"] == "sha256=" + digest
        return httpx.Response(200)

    original = httpx.AsyncClient
    def client(**kwargs):
        assert kwargs == {"trust_env": False, "follow_redirects": False, "timeout": 5.0}
        return original(transport=httpx.MockTransport(capture), **kwargs)
    monkeypatch.setattr(httpx, "AsyncClient", client)
    count = asyncio.run(worker.deliver_due(store, now=now))
    assert count == len(requests) == int(expected == "delivered")
    assert asyncio.run(delivery_row(store, delivery))["state"] == expected


def test_offline_worker_preserves_queue_without_provider_key(queued, monkeypatch):
    store, delivery, now = queued
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "true")
    monkeypatch.delenv("PADDLE_API_KEY", raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: pytest.fail("unexpected DNS"))
    monkeypatch.setattr(worker, "PaddleGateway", lambda: pytest.fail("unexpected Paddle client"))
    async def process_local_event():
        event_id = str(uuid4())
        async with store.sessions.begin() as session:
            await session.execute(billing_events.insert().values(provider_event_id=event_id,
                payload={"event_type": "unknown", "data": {}}, received_at=now))
        await worker.run_once(store)
        async with store.sessions() as session:
            assert await session.scalar(select(billing_events.c.processed_at).where(
                billing_events.c.provider_event_id == event_id)) is not None
    asyncio.run(process_local_event())
    assert asyncio.run(worker.deliver_due(store, now=now)) == 0
    row = asyncio.run(delivery_row(store, delivery))
    assert (row["state"], row["attempts"], row["lease_until"]) == ("pending", 0, None)


def test_disconnected_worker_entry_point_starts_and_closes_store(monkeypatch):
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///unused")
    monkeypatch.delenv("PADDLE_API_KEY", raising=False)
    store = Mock(close=AsyncMock())
    tick = AsyncMock()
    monkeypatch.setattr(worker, "PostgresStore", lambda url: store)
    monkeypatch.setattr(worker, "PaddleGateway", lambda: pytest.fail("unexpected Paddle client"))
    monkeypatch.setattr(worker, "run_once", tick)
    monkeypatch.setattr(worker.asyncio, "sleep", AsyncMock(side_effect=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.main())
    tick.assert_awaited_once_with(store, None)
    store.close.assert_awaited_once_with()
