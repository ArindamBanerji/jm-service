"""Webhook scheduling, retention, registration and key-rotation contracts."""
import asyncio
import json
import os
import socket
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import func, insert, select, text, update

import scheduler
import webhook_router
import webhook_security
from db import webhook_store
from db.migrate import upgrade_webhook_dispatch
from db.models import ApiKey, SchedulerJob, WebhookAttempt, WebhookDelivery, WebhookEndpoint, WebhookEvent
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire
from tests.harness.test_prompt_e_webhooks import _endpoint, _event, _project

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def synthetic_receivers(monkeypatch):
    monkeypatch.setattr(webhook_router, "validate_public_https", AsyncMock(return_value="8.8.8.8"))
    monkeypatch.setattr(scheduler, "validate_public_https", AsyncMock(return_value="8.8.8.8"))


async def test_noop_patch_preserves_claims_and_real_change_fences(wire):
    project = await _project(wire)
    events = ["prediction.auto_approved", "label.verified"]
    endpoint = await _endpoint(wire, project, events=events)
    url = f"/v1/projects/{project}/webhooks/{endpoint['id']}"
    await _event(wire, project, "first")
    await _event(wire, project, "second")
    claim, = await scheduler._claim_webhook_deliveries()
    same = await wire.request("PATCH", url, json={"url": endpoint["url"], "subscribed_events": events[::-1]})
    assert same.json()["destination_version"] == 1
    async with wire.factory.sessions() as session:
        assert sorted(await session.scalars(select(WebhookDelivery.state))) == ["leased", "pending"]
    await wire.request("PATCH", url, json={"subscribed_events": ["label.verified"]})
    async with wire.factory.sessions() as session:
        assert (await session.get(WebhookDelivery, claim.delivery_id)).lease_token == claim.lease_token
    changed = await wire.request("PATCH", url, json={"url": endpoint["url"] + "/new"})
    assert changed.json()["destination_version"] == 2
    async with wire.factory.sessions() as session:
        assert list(await session.scalars(select(WebhookDelivery.state))) == ["cancelled", "cancelled"]


async def test_archive_pages_and_latest_health_after_rotation(wire, monkeypatch):
    project = await _project(wire)
    path = f"/v1/projects/{project}/webhooks"
    for i in range(4):
        old = await _endpoint(wire, project, suffix=str(i))
        await wire.request("DELETE", path + "/" + old["id"])
    current = await _endpoint(wire, project)
    url = path + "/" + current["id"]
    queued = (await wire.request("POST", url + "/test", status=202)).json()
    monkeypatch.setattr(scheduler, "_send_webhook", AsyncMock(return_value=scheduler.DeliveryResult(204, None)))
    assert await scheduler.dispatch_webhooks_once() == 1
    assert (await wire.request("GET", url + "/deliveries")).json()["items"][0]["id"] == queued["delivery_id"]
    health = (await wire.request("GET", path + "/health")).json()
    assert health["total"] == health["healthy"] == 1
    page = (await wire.request("GET", path, params={"active": "false", "offset": 1, "limit": 2})).json()
    assert len(page) == 2 and all(not item["active"] for item in page)
    await wire.request("POST", url + "/rotate")
    assert (await wire.request("GET", path + "/health")).json()["items"][0]["status"] == "awaiting"


async def test_later_endpoints_claim_before_served_endpoints_repeat(wire, monkeypatch):
    project = await _project(wire)
    for i in range(5):
        await _endpoint(wire, project, suffix=str(i))
    first = await _event(wire, project, "first")
    second = await _event(wire, project, "second")
    monkeypatch.setattr(scheduler, "_send_webhook", AsyncMock(return_value=scheduler.DeliveryResult(204, None)))
    served = set()
    for _ in range(5):
        claim, = await scheduler._claim_webhook_deliveries(1)
        assert claim.event_id == first and claim.endpoint_id not in served
        served.add(claim.endpoint_id)
        await scheduler._deliver_claim(claim)
    claim, = await scheduler._claim_webhook_deliveries(1)
    assert claim.event_id == second


async def test_retry_jitter_cooldown_and_fifo(wire, monkeypatch):
    project = await _project(wire)
    for i in range(3):
        await _endpoint(wire, project, suffix=str(i))
    first = await _event(wire, project, "first")
    await _event(wire, project, "second")
    monkeypatch.setattr(scheduler, "_send_webhook", AsyncMock(return_value=scheduler.DeliveryResult(429, "http_error", 120)))
    delays = iter([0.0, 1.0, 2.0])
    monkeypatch.setattr(scheduler.random, "uniform", lambda lo, hi: next(delays))
    claims = await scheduler._claim_webhook_deliveries()
    for claim in claims:
        await scheduler._deliver_claim(claim)
    assert len(claims) == 3 and not await scheduler._claim_webhook_deliveries()
    async with wire.factory.sessions() as session:
        rows = (await session.execute(select(WebhookDelivery, WebhookAttempt, WebhookEndpoint)
                .join(WebhookAttempt, WebhookAttempt.delivery_id == WebhookDelivery.id)
                .join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id))).all()
        elapsed = []
        for delivery, attempt, endpoint in rows:
            assert delivery.event_id == first and delivery.state == "pending"
            assert delivery.next_attempt_at == endpoint.cooldown_until
            elapsed.append((delivery.next_attempt_at - attempt.finished_at).total_seconds())
        assert sorted(elapsed) == [120.0, 121.0, 122.0]


async def test_retry_after_http_dates_and_cap():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert scheduler._retry_after("10000", now) == 3600
    assert scheduler._retry_after(format_datetime(now + timedelta(seconds=90)), now) == 90
    assert scheduler._retry_after("invalid", now) == 0


async def test_destination_policy(monkeypatch):
    def resolve(host, port, *unused):
        address = "8.8.8.8" if host == "receiver.test" else host
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (address, port))]
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DLJ_WEBHOOK_ALLOW_HTTP", "1")
    for target in ["http://receiver.test", "https://receiver.test:8443", "https://127.0.0.1", "https://10.0.0.8"]:
        with pytest.raises(HTTPException) as exc:
            await webhook_security.validate_public_https(target)
        assert exc.value.status_code == 422
    assert await webhook_security.validate_public_https("https://receiver.test:443") == "8.8.8.8"
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
    monkeypatch.delenv("RAILWAY_ENVIRONMENT_NAME", raising=False)
    assert await webhook_security.validate_public_https("http://receiver.test") == "8.8.8.8"


async def test_missing_key_and_legacy_rewrap_preserve_queued_signature(wire, monkeypatch):
    project = await _project(wire)
    target = await _endpoint(wire, project)
    plaintext = target["signing_secret"]
    old = os.environ["WEBHOOK_ENCRYPTION_KEY"]
    legacy = Fernet(old.encode()).encrypt(plaintext.encode())
    async with wire.factory.sessions.begin() as session:
        endpoint = await session.get(WebhookEndpoint, UUID(target["id"]))
        assert plaintext.encode() not in endpoint.secret_ciphertext
        endpoint.secret_ciphertext = legacy
    await _event(wire, project)
    monkeypatch.setenv("WEBHOOK_ENCRYPTION_KEY", Fernet.generate_key().decode())
    assert await scheduler.dispatch_webhooks_once() == 1
    async with wire.factory.sessions.begin() as session:
        delivery = (await session.scalars(select(WebhookDelivery))).one()
        assert delivery.attempts == 0 and delivery.state == "pending"
        assert await session.scalar(select(func.count()).select_from(WebhookAttempt)) == 0
        delivery.next_attempt_at = datetime.now(timezone.utc)
        await session.execute(update(WebhookEndpoint).values(cooldown_until=None))
    monkeypatch.setenv("WEBHOOK_ENCRYPTION_PREVIOUS_KEYS", json.dumps([old]))
    assert await webhook_store.rewrap(wire.factory.sessions) == 1
    monkeypatch.delenv("WEBHOOK_ENCRYPTION_PREVIOUS_KEYS")
    assert await webhook_store.rewrap(wire.factory.sessions) == 0

    async def signed(url, ciphertext, body, version):
        assert ciphertext != legacy and plaintext.encode() not in ciphertext
        secret = webhook_security.decrypt_secret(ciphertext)
        assert webhook_security.signature(secret, "123", body) == webhook_security.signature(plaintext, "123", body)
        assert version == 1
        return scheduler.DeliveryResult(200, None)
    monkeypatch.setattr(scheduler, "_send_webhook", signed)
    assert await scheduler.dispatch_webhooks_once() == 1


async def test_claiming_maintenance_across_workers_and_restart(wire, monkeypatch):
    good = AsyncMock()
    broken = AsyncMock(side_effect=ValueError("fixture"))
    monkeypatch.setattr(scheduler, "_jobs", lambda: [("good", good, 3600), ("broken", broken, 3600)])
    await asyncio.gather(scheduler.run_scheduled_tasks(), scheduler.run_scheduled_tasks())
    await scheduler.run_scheduled_tasks()
    good.assert_awaited_once()
    broken.assert_awaited_once()
    async with wire.factory.sessions() as session:
        done = await session.get(SchedulerJob, "good")
        failed = await session.get(SchedulerJob, "broken")
        assert done.lease_token is None and failed.lease_token is None
        assert done.next_run_at > failed.next_run_at + timedelta(minutes=55)


async def test_ten_thousand_expired_deliveries_removed_in_committed_pages(wire, monkeypatch):
    project = await _project(wire)
    endpoint = await _endpoint(wire, project)
    recent = await _event(wire, project, "live")
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=40)
    async with wire.factory.sessions.begin() as session:
        for start in range(0, 10000, 500):
            events = [dict(id=uuid4(), project_id=UUID(project), event_type="label.verified",
                           transition_key=str(i), canonical_body="{}", schema_version=1,
                           created_at=old) for i in range(start, start + 500)]
            await session.execute(insert(WebhookEvent), events)
            await session.execute(insert(WebhookDelivery), [
                dict(id=uuid4(), event_id=e["id"], endpoint_id=UUID(endpoint["id"]),
                     destination_version=1, state="cancelled", attempts=0, created_at=old,
                     terminal_at=old) for e in events])
    page_sizes = []
    prune_page = webhook_store.prune_page

    async def observe(sessions, cutoff, size):
        removed = await prune_page(sessions, cutoff, size)
        page_sizes.append(removed)
        if len(page_sizes) == 1:
            claim, = await scheduler._claim_webhook_deliveries(1)
            assert claim.event_id == recent
        return removed

    monkeypatch.setattr(webhook_store, "prune_page", observe)
    monkeypatch.setenv("DLJ_WEBHOOK_PURGE_PAGE_SIZE", "256")
    assert await webhook_store.prune_history(wire.factory.sessions) == 20000
    assert len(page_sizes) == 40
    assert all(d <= 256 and e <= 256 for d, e in page_sizes)
    async with wire.factory.sessions() as session:
        assert await session.get(WebhookEvent, recent) is not None
        assert await session.scalar(select(func.count()).select_from(WebhookDelivery)) == 1


async def test_backlogged_receiver_does_not_block_healthy_subscriber(wire):
    project = await _project(wire)
    stalled = UUID((await _endpoint(wire, project, suffix="stalled"))["id"])
    fast = UUID((await _endpoint(wire, project, suffix="fast"))["id"])
    now = datetime.now(timezone.utc)
    async with wire.factory.sessions.begin() as session:
        await session.execute(update(WebhookEndpoint).where(WebhookEndpoint.id == stalled)
                              .values(cooldown_until=now + timedelta(minutes=1)))
        events = [dict(id=uuid4(), project_id=UUID(project), event_type="label.verified",
                       transition_key=str(i), canonical_body="{}", schema_version=1,
                       created_at=now) for i in range(1000)]
        await session.execute(insert(WebhookEvent), events)
        await session.execute(insert(WebhookDelivery), [
            dict(id=uuid4(), event_id=e["id"], endpoint_id=stalled, destination_version=1,
                 state="pending", attempts=1, created_at=now, next_attempt_at=now) for e in events])
    new = await _event(wire, project, "next")
    async with wire.factory.sessions() as session:
        assert await session.get(WebhookEvent, new) is not None
        assert list(await session.scalars(select(WebhookDelivery.endpoint_id)
                                          .where(WebhookDelivery.event_id == new))) == [fast]
        assert (await session.get(WebhookEndpoint, stalled)).skipped_while_backlogged == 1


async def test_trial_email_releases_connection_and_fences_concurrent_worker(wire, monkeypatch):
    now = datetime.now(timezone.utc)
    async with wire.factory.sessions.begin() as session:
        await session.execute(update(ApiKey).where(ApiKey.tenant_id == wire.factory.tenant)
                              .values(tier="trial", subscription_state="trial", created_at=now - timedelta(days=12),
                                      contact_email="test@example.test"))
    entered, release = asyncio.Event(), asyncio.Event()
    tokens = []

    async def provider(to, subject, html, *, idempotency_key):
        tokens.append(idempotency_key)
        entered.set()
        await release.wait()
        return len(tokens) > 1

    monkeypatch.setattr(scheduler, "send_email", provider)
    first = asyncio.create_task(scheduler.send_trial_expiry_emails())
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            assert await scheduler.send_trial_expiry_emails() == 0
            async with wire.factory.sessions.begin() as session:
                key = (await session.scalars(select(ApiKey).with_for_update(nowait=True))).one()
                assert key.trial_notice_token and key.trial_expiring_email_sent_at is None
    finally:
        release.set()
        assert await first == 0
    async with wire.factory.sessions.begin() as session:
        await session.execute(update(ApiKey).values(trial_notice_until=now - timedelta(seconds=1)))
    assert await scheduler.send_trial_expiry_emails() == 1
    assert len(tokens) == 2 and tokens[0] == tokens[1]


async def test_migration_backfills_legacy_fifo_and_health(wire, db_engine):
    project = await _project(wire)
    target = await _endpoint(wire, project)
    event_id = await _event(wire, project)
    now = datetime.now(timezone.utc)
    async with wire.factory.sessions.begin() as session:
        delivery = (await session.scalars(select(WebhookDelivery))).one()
        delivery_id = delivery.id
        delivery.state, delivery.attempts = "delivered", 1
        delivery.delivered_at = now
        session.add(WebhookAttempt(delivery_id=delivery_id, attempt_no=1, started_at=now, finished_at=now))
    async with db_engine.begin() as conn:
        await conn.execute(text("ALTER TABLE webhook_endpoint DROP COLUMN latest_delivery_id"))
        await conn.execute(text("DROP INDEX ix_delivery_head"))
        await conn.execute(text("DROP INDEX ix_delivery_history"))
        await conn.execute(text("ALTER TABLE webhook_delivery DROP COLUMN created_at"))
        await conn.run_sync(upgrade_webhook_dispatch)
    async with wire.factory.sessions() as session:
        endpoint = await session.get(WebhookEndpoint, UUID(target["id"]))
        delivery = await session.get(WebhookDelivery, delivery_id)
        event = await session.get(WebhookEvent, event_id)
        assert endpoint.latest_delivery_id == delivery_id
        assert delivery.created_at == event.created_at
        assert delivery.terminal_at == delivery.delivered_at


async def test_endpoint_rate_budget_persists_between_workers(wire, monkeypatch):
    project = await _project(wire)
    await _endpoint(wire, project)
    for i in range(6):
        await _event(wire, project, str(i))
    clock = datetime.now(timezone.utc)

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock

    monkeypatch.setattr(scheduler, "datetime", FixedClock)
    monkeypatch.setattr(scheduler, "_send_webhook", AsyncMock(return_value=scheduler.DeliveryResult(204, None)))
    for _ in range(scheduler.WEBHOOK_ENDPOINT_BURST):
        assert await scheduler.dispatch_webhooks_once() == 1
    assert await scheduler.dispatch_webhooks_once() == 0
    clock += scheduler.WEBHOOK_ENDPOINT_INTERVAL
    assert await scheduler.dispatch_webhooks_once() == 1
    assert await scheduler.dispatch_webhooks_once() == 0
