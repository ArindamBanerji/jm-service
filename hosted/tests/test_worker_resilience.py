import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import OperationalError

from jm_hosted import worker
from jm_hosted.db.models import billing_events, deliveries, webhook_configs, entities, entity_dream_rules, entity_dream_runs, entity_dream_items
from jm_hosted.storage.entity_dream import evaluate_rule, retry_delay
from tests.test_delivery import queued, delivery_row
from tests.p3_helpers import space, tenant


@pytest.mark.asyncio
async def test_retryable_poll_recovers_then_resets_backoff(monkeypatch):
    error = OperationalError("SELECT 1", (), Exception())
    poll = AsyncMock(side_effect=[error] * 9 + [None, error])
    sleeps = []
    async def sleep(delay):
        sleeps.append(delay)
        if len(sleeps) == 11:
            raise asyncio.CancelledError
    monkeypatch.setenv("DATABASE_URL", "sqlite:///fixture")
    monkeypatch.delenv("PADDLE_API_KEY", raising=False)
    store = Mock(close=AsyncMock())
    monkeypatch.setattr(worker, "PostgresStore", lambda url: store)
    monkeypatch.setattr(worker, "run_once", poll)
    monkeypatch.setattr(worker.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await worker.main()
    assert sleeps == [1, 2, 4, 8, 16, 32, 60, 60, 60, 60, 1]
    store.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_deferred_page_cannot_starve_new_events(db_client):
    store = db_client.app.state.store
    now = datetime.now(timezone.utc)
    payload = {"event_type": "subscription.activated", "data": {"id": "unbound"}}
    async with store.sessions.begin() as session:
        await session.execute(billing_events.insert(), [
            dict(provider_event_id=str(i), received_at=now, next_attempt_at=now, payload=payload)
            for i in range(105)])
    assert await store.insert_billing_event("valid", {"event_type": "ignored", "data": {}})
    assert not await store.insert_billing_event("valid", payload)
    await worker.run_once(store)
    await worker.run_once(store)
    async with store.sessions.begin() as session:
        rows = (await session.execute(select(billing_events))).mappings().all()
        assert len(rows) == 106
        assert all(r["attempts"] == 1 for r in rows)
        assert {r["provider_event_id"] for r in rows if r["processed_at"]} == {"valid"}
        await session.execute(billing_events.update().where(billing_events.c.provider_event_id == "0")
                              .values(attempts=9, next_attempt_at=now))
    await worker.run_once(store)
    await worker.run_once(store)
    async with store.sessions() as session:
        row = (await session.execute(select(billing_events).where(
            billing_events.c.provider_event_id == "0"))).mappings().one()
        assert (row["review_required"], row["attempts"], row["processed_at"]) == (True, 10, None)


def test_bad_ciphertext_does_not_block_another_delivery(queued, monkeypatch):
    from cryptography.fernet import Fernet
    import os
    store, first, now = queued
    second = str(uuid4())
    async def exercise():
        async with store.sessions.begin() as session:
            orig = (await session.execute(select(deliveries))).mappings().one()
            hook = (await session.execute(select(webhook_configs))).mappings().one()
            await session.execute(webhook_configs.update().values(secret_ciphertext=b"broken"))
            other_hook = str(uuid4())
            await session.execute(webhook_configs.insert().values(**{**hook, "id": other_hook}))
            await session.execute(deliveries.insert().values(**{**orig, "id": second, "hook_id": other_hook,
                "due_at": now + timedelta(milliseconds=1)}))
        async def send(row, timestamp):
            Fernet(os.environ["HOOK_ENCRYPTION_KEY"]).decrypt(row["secret_ciphertext"])
            return 204
        monkeypatch.setattr(worker, "_send", send)
        assert await worker.deliver_due(store, now=now + timedelta(seconds=1)) == 1
        assert (await delivery_row(store, first))["state"] == "dead_letter"
        assert (await delivery_row(store, second))["state"] == "delivered"
    asyncio.run(exercise())

@pytest.mark.asyncio
async def test_database_rejects_one_event_without_stranding_claimed_neighbors(db_client, monkeypatch):
    from sqlalchemy.exc import DataError
    store = db_client.app.state.store
    for identifier in ("bad", "good"):
        await store.insert_billing_event(identifier, {"event_type": "ignored", "data": {}})
    process = worker.process_event
    async def reject_one(store, event_id, *args, **kwargs):
        if event_id == "bad":
            raise DataError("invalid field", (), ValueError())
        await process(store, event_id, *args, **kwargs)
    monkeypatch.setattr(worker, "process_event", reject_one)
    await worker.run_once(store)
    async with store.sessions() as session:
        rows = (await session.execute(select(billing_events).order_by(billing_events.c.provider_event_id))).mappings().all()
        assert rows[0]["review_required"] and rows[0]["processed_at"] is None
        assert rows[1]["processed_at"] is not None


def test_dream_retry_jitter_and_source_time_are_worker_safe() -> None:
    source = datetime(2026, 12, 12, tzinfo=timezone.utc)
    result = evaluate_rule("stale_field_decay", {
        "field": "state.value", "half_life_seconds": 60, "source_time": "source_watermark"},
        {"state": {"value": 1.0}}, now=source + timedelta(seconds=60), source_watermark=source)
    assert result["value"] == pytest.approx(0.5)
    assert 0 <= retry_delay(5) <= 32


@pytest.mark.asyncio
async def test_dream_worker_commits_cursor_once_and_takes_over_expired_lease(db_client) -> None:
    tenant_id, owner = tenant(db_client)
    space_id = space(db_client, owner)
    store = db_client.app.state.store
    entity_id, rule_id, run_id = (str(uuid4()) for _ in range(3))
    now = datetime.now(timezone.utc)
    async with store.sessions.begin() as session:
        await session.execute(insert(entities).values(
            id=entity_id, tenant_id=tenant_id, space_id=space_id, entity_type="customer",
            display_name="dream", metadata={}, state={"value": 1.0}, revision=1, last_seq=0,
            created_at=now, updated_at=now))
        await session.execute(insert(entity_dream_rules).values(
            id=rule_id, tenant_id=tenant_id, space_id=space_id, rule_version=1, name="fresh",
            rule_type="recompute", definition={"fields": ["state.value"]}, status="active", created_by="owner",
            created_at=now, updated_at=now))
        await session.execute(insert(entity_dream_runs).values(
            id=run_id, tenant_id=tenant_id, space_id=space_id, rule_id=rule_id, rule_version=1,
            epoch=0, trigger="manual", status="queued", next_due_at=now, created_at=now, updated_at=now))
    assert await worker.dream_tick(store, worker_id="one", now=now) == 1
    assert await worker.dream_tick(store, worker_id="two", now=now + timedelta(seconds=46)) == 1
    async with store.sessions() as session:
        item = (await session.execute(select(entity_dream_items).where(
            entity_dream_items.c.run_id == run_id))).mappings().one()
        run = (await session.execute(select(entity_dream_runs).where(
            entity_dream_runs.c.id == run_id))).mappings().one()
    assert item["state"] == "completed"
    assert run["status"] == "completed"
