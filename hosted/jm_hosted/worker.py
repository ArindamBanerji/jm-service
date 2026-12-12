"""Subscription-event and webhook delivery worker."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from collections.abc import Awaitable, Callable
from cryptography.fernet import InvalidToken
from dakshineshwari_common.egress import no_egress
import httpx
from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.exc import DataError, IntegrityError

from jm_hosted.billing.paddle import PaddleGateway, process_event
from jm_hosted.db.models import billing_events, deliveries, decisions, observations, log_entries, pending_billing, spaces, public_rate_windows, rate_windows, webhook_configs
from jm_hosted.safety.hook_keys import configured_keys, unwrap
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.webhook_destination import public_destination


async def prune_rate_windows(store: PostgresStore, now: datetime, *, max_batches: int = 16) -> None:
    # Bound the transaction, and allow a polling worker to catch up with many
    # tenants expiring in one minute. Each delete uses a time-leading index.
    for buckets in (rate_windows, public_rate_windows):
        primary_key = list(buckets.primary_key.columns)
        expired = select(*primary_key).where(buckets.c.minute < now - timedelta(days=1)).order_by(
            buckets.c.minute, *primary_key).limit(1000)
        for _ in range(max_batches):
            async with store.sessions.begin() as session:
                removed = await session.execute(delete(buckets).where(tuple_(*primary_key).in_(expired))
                                                .returning(buckets.c.used))
                count = len(removed.all())
            if count < 1000:
                break


async def prune_logs(store: PostgresStore) -> None:
    for _ in range(16):
        async with store.sessions.begin() as session:
            now = (await session.execute(select(func.current_timestamp()))).scalar_one()
            cutoff = now - timedelta(days=30)
            expired = select(log_entries.c.id).where(log_entries.c.received_at < cutoff).order_by(
                log_entries.c.received_at, log_entries.c.id).limit(1000).with_for_update(skip_locked=True)
            removed = await session.execute(delete(log_entries).where(log_entries.c.id.in_(expired))
                                            .returning(log_entries.c.id))
            if len(removed.all()) < 1000:
                break


async def _billing_tick(store: PostgresStore, gateway: PaddleGateway | None) -> None:
    now = datetime.now(timezone.utc)
    await prune_logs(store)
    await prune_rate_windows(store, now)
    async with store.sessions.begin() as session:
        due = pending_billing & (billing_events.c.next_attempt_at <= now)
        candidates = select(billing_events.c.provider_event_id).where(due).order_by(
            billing_events.c.next_attempt_at, billing_events.c.provider_event_id
        ).limit(100).with_for_update(skip_locked=True)
        claimed = (await session.execute(update(billing_events).where(
            due, billing_events.c.provider_event_id.in_(candidates)
        ).values(attempts=billing_events.c.attempts + 1, next_attempt_at=now + timedelta(minutes=5))
          .returning(billing_events.c.provider_event_id, billing_events.c.attempts))).all()
    for event_id, attempt in claimed:
        invalid = False
        try:
            await process_event(store, event_id, gateway, attempt=attempt)
        except (DataError, IntegrityError, ValueError, TypeError, KeyError, AttributeError) as exc:
            invalid = True
            logging.getLogger(__name__).warning("Invalid billing event %s (%s)", event_id, type(exc).__name__)
        # A completed event no longer matches. A reclaimed lease has a new attempt.
        async with store.sessions.begin() as session:
            await session.execute(update(billing_events).where(pending_billing,
                billing_events.c.provider_event_id == event_id, billing_events.c.attempts == attempt
            ).values(review_required=invalid or attempt >= 10, next_attempt_at=datetime.now(timezone.utc)
                     + timedelta(seconds=min(3600, 30 * 2 ** min(attempt - 1, 7)))))


async def run_once(store: PostgresStore, gateway: PaddleGateway | None = None) -> None:
    await _billing_tick(store, gateway)
    await deliver_due(store)


RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30),
                timedelta(hours=2), timedelta(hours=12))


async def _send(row: dict[str, Any], timestamp: str, client: httpx.AsyncClient | None = None) -> int:
    target, address = await asyncio.to_thread(public_destination, row["url"])
    body = json.dumps(row["payload"], separators=(",", ":"), sort_keys=True).encode()
    secret = unwrap(configured_keys(), str(row["tenant_id"]), bytes(row["secret_ciphertext"]))
    signature = hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    headers = {"Host": target.netloc.decode("ascii"), "X-JM-Event-ID": str(row["id"]),
               "X-JM-Timestamp": timestamp, "X-JM-Signature": "sha256=" + signature,
               "Content-Type": "application/json"}
    async def post(sender: httpx.AsyncClient) -> int:
        async with sender.stream("POST", target.copy_with(host=address), content=body, headers=headers,
                                 extensions={"sni_hostname": target.raw_host.decode("ascii")}) as response:
            return response.status_code
    if client is not None:
        return await post(client)
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5.0) as sender:
        return await post(sender)


async def deliver_due(store: PostgresStore, *, now: datetime | None = None,
                      client: httpx.AsyncClient | None = None) -> int:
    """Lease one row per send. The monotonic attempt number fences completion."""
    if no_egress() or not os.environ.get("HOOK_ENCRYPTION_KEY"):
        return 0
    current = now or datetime.now(timezone.utc)
    abandoned = (deliveries.c.state == "sending") & (deliveries.c.lease_until <= current)
    async with store.sessions.begin() as session:
        inactive = deliveries.c.hook_id.in_(select(webhook_configs.c.id).where(webhook_configs.c.active.is_(False)))
        c = deliveries.c
        # Keep pending cancellation on the hook/state index and expired work on the lease index.
        transitions = (
            ("cancelled", inactive & (c.state == "pending"), (c.hook_id, c.id)),
            ("cancelled", inactive & abandoned, (c.lease_until, c.id)),
            ("dead_letter", ~inactive & abandoned & (c.attempts > len(RETRY_DELAYS)), (c.lease_until, c.id)),
        )
        for state, predicate, ordering in transitions:
            page = select(c.id).where(predicate).order_by(*ordering).limit(256).with_for_update(skip_locked=True)
            await session.execute(update(deliveries).where(predicate, c.id.in_(page))
                                  .values(state=state, lease_until=None))
    delivered = 0
    for _ in range(100):
        current = now or datetime.now(timezone.utc)
        send_deadline = asyncio.get_running_loop().time() + 10
        due = (((deliveries.c.state == "pending") & (deliveries.c.due_at <= current)) |
               ((deliveries.c.state == "sending") & (deliveries.c.lease_until <= current)))
        async with store.sessions.begin() as session:
            row = (await session.execute(select(deliveries, spaces.c.tenant_id, spaces.c.id.label("space_id"), decisions.c.entity_id,
                webhook_configs.c.url, webhook_configs.c.secret_ciphertext).join(webhook_configs, webhook_configs.c.id == deliveries.c.hook_id)
                .join(spaces, spaces.c.id == webhook_configs.c.space_id)
                .join(observations, observations.c.id == deliveries.c.observation_id)
                .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
                .where(webhook_configs.c.active.is_(True), due, deliveries.c.attempts <= len(RETRY_DELAYS))
                .order_by(deliveries.c.due_at, deliveries.c.id)
                .with_for_update(of=deliveries, skip_locked=True).limit(1))).mappings().first()
            if row is None:
                break
            if row["entity_id"] is not None and await store.entity_barrier_active(str(row["space_id"]), str(row["entity_id"])):
                async with store.sessions.begin() as session:
                    await session.execute(update(deliveries).where(deliveries.c.id == row["id"])
                                          .values(state="cancelled", lease_until=None))
                continue
            attempt = int(row["attempts"]) + 1
            lease = current + timedelta(seconds=30)
            owned = (await session.execute(update(deliveries).where(deliveries.c.id == row["id"],
                due, deliveries.c.attempts == row["attempts"]).values(state="sending", attempts=attempt,
                lease_until=lease).returning(deliveries.c.id))).scalar_one_or_none()
            if owned is None:
                continue
        try:
            async with asyncio.timeout_at(send_deadline):
                if client is None:
                    status = await _send(dict(row), current.isoformat())
                else:
                    status = await _send(dict(row), current.isoformat(), client)
        except (OSError, httpx.HTTPError):
            status = 503
        except (InvalidToken, ValueError):
            # Invalid stored secrets and unsafe destinations are terminal. DNS/network failures above can recover.
            status = 422
        finished = now or datetime.now(timezone.utc)
        values: dict[str, Any] = {"lease_until": None}
        if 200 <= status < 300:
            values["state"] = "delivered"
        elif attempt <= len(RETRY_DELAYS) and (status in {408, 429} or status >= 500):
            values.update(state="pending", due_at=finished + RETRY_DELAYS[attempt - 1])
        else:
            values["state"] = "dead_letter"
        async with store.sessions.begin() as session:
            completed = (await session.execute(update(deliveries).where(
                deliveries.c.id == row["id"], deliveries.c.state == "sending",
                deliveries.c.attempts == attempt, deliveries.c.lease_until == lease,
                deliveries.c.lease_until > finished).values(**values).returning(deliveries.c.id))).scalar_one_or_none()
            if completed is not None and values["state"] == "delivered":
                delivered += 1
    return delivered


async def _poll(tick: Callable[[], Awaitable[Any]], interval: int) -> None:
    backoff = 1
    while True:
        try:
            await tick()
        except Exception as exc:
            logging.getLogger(__name__).warning("Worker poll failed (%s)", type(exc).__name__)
            await asyncio.sleep(backoff)
            backoff = min(60, backoff * 2)
        else:
            backoff = 1
            await asyncio.sleep(interval)


async def main() -> None:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError("DATABASE_URL required")
    sending = not no_egress() and bool(os.environ.get("HOOK_ENCRYPTION_KEY"))
    if sending or (not no_egress() and os.environ.get("JM_ENV") == "production"):
        configured_keys()
    store = PostgresStore(url, role="worker") if url.startswith("postgres") else PostgresStore(url)
    try:
        gateway = PaddleGateway() if not no_egress() and os.environ.get("PADDLE_API_KEY") else None
        if not sending:
            await _poll(lambda: run_once(store, gateway), 60)
            return
        # Connections target a pinned IP while TLS and Host identify the original domain.
        # Two distinct domains can share that IP, so never recycle a TLS session between sends.
        limits = httpx.Limits(max_connections=4, max_keepalive_connections=0)
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5.0, limits=limits) as client:
            async with asyncio.TaskGroup() as group:
                group.create_task(_poll(lambda: _billing_tick(store, gateway), 60))
                for _ in range(4):
                    group.create_task(_poll(lambda: deliver_due(store, client=client), 1))
    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
