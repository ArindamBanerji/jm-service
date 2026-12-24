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
from jm_hosted.db.models import (billing_events, deliveries, decisions, observations, log_entries,
    pending_billing, spaces, public_rate_windows, rate_windows, webhook_configs,
    entities, entity_dream_rules, entity_dream_runs, entity_dream_schedules, entity_dream_items,
    entity_dream_tenant_slots, entity_epochs)
from jm_hosted.billing.metering import current_plan
from jm_hosted.storage.entity_dream import (
    MAX_ATTEMPTS, PAGE_SIZE, DreamLeaseLost, claim_item, claim_runs, commit_item, enqueue_run,
    evaluate_rule, page_entities, retry_delay,
)
from jm_hosted.safety.entity_keys import open_sealed
from jm_hosted.safety.hook_keys import configured_keys, unwrap
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.webhook_destination import public_destination

_REGISTERED_DREAM_SCHEDULERS: dict[str, Any] = {}


def register_dream_scheduler(tenant_id: str, scheduler: Any) -> None:
    """Expose API-process connector schedulers to the periodic worker seam."""
    _REGISTERED_DREAM_SCHEDULERS[str(tenant_id)] = scheduler


async def connector_dream_tick(store: PostgresStore | None = None) -> int:
    """Run due connector enrichment before the durable Dream pass."""
    processed = 0
    from jm_hosted.dream import DreamEnrichmentWorker, DreamScheduler
    from jm_hosted.events import inbox

    due = {tenant for tenant, scheduler in tuple(_REGISTERED_DREAM_SCHEDULERS.items()) if scheduler.due()}
    if store is not None:
        async with store.sessions() as session:
            due.update(await inbox.due_tenants(session, datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
    for tenant in due:
        scheduler = _REGISTERED_DREAM_SCHEDULERS.get(tenant)
        if scheduler is None:
            scheduler = DreamScheduler(DreamEnrichmentWorker(tenant_id=tenant), tenant_id=tenant)
            register_dream_scheduler(tenant, scheduler)
        before = scheduler.events_processed
        if store is None:
            scheduler.trigger()
        else:
            await inbox.run_cycle(store, tenant, scheduler)
        processed += scheduler.events_processed - before
    return processed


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
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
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
            ).values(review_required=invalid or attempt >= 10, next_attempt_at=datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
                     + timedelta(seconds=min(3600, 30 * 2 ** min(attempt - 1, 7)))))


async def run_once(store: PostgresStore, gateway: PaddleGateway | None = None) -> None:
    await _billing_tick(store, gateway)
    await deliver_due(store)


async def _schedule_dream_runs(store: PostgresStore, *, now: datetime) -> int:
    """Materialize at most one coalesced run per due schedule."""
    created = 0
    async with store.sessions.begin() as session:
        schedules = list((await session.execute(select(entity_dream_schedules).where(
            entity_dream_schedules.c.enabled.is_(True), entity_dream_schedules.c.next_run_at.is_not(None),
            entity_dream_schedules.c.next_run_at <= now).order_by(
                entity_dream_schedules.c.next_run_at, entity_dream_schedules.c.tenant_id,
                entity_dream_schedules.c.id).limit(16).with_for_update(skip_locked=True))).mappings())
        for schedule in schedules:
            plan = await current_plan(session, str(schedule["tenant_id"]), now)
            rule = (await session.execute(select(entity_dream_rules).where(
                entity_dream_rules.c.id == schedule["rule_id"], entity_dream_rules.c.status == "active"))).mappings().first()
            if plan not in {"pro", "business", "enterprise"} or rule is None:
                # A downgrade disables future claims. Existing manual runs remain durable.
                await session.execute(update(entity_dream_schedules).where(
                    entity_dream_schedules.c.id == schedule["id"]).values(enabled=False, next_run_at=None,
                                                                          revision=entity_dream_schedules.c.revision + 1,
                                                                          updated_at=now))
                continue
            epoch = int((await session.scalar(select(entity_epochs.c.epoch).where(
                entity_epochs.c.space_id == schedule["space_id"], entity_epochs.c.state == "active"
            ).order_by(entity_epochs.c.epoch.desc()).limit(1))) or 0)
            await enqueue_run(session, tenant_id=str(schedule["tenant_id"]), space_id=str(schedule["space_id"]),
                              rule=dict(rule), epoch=epoch, trigger="catchup" if schedule["last_scheduled_for"] else "scheduled",
                              scheduled_for=schedule["next_run_at"], now=now)
            created += 1
            # Coalesce all missed intervals into this one admitted run.
            await session.execute(update(entity_dream_schedules).where(
                entity_dream_schedules.c.id == schedule["id"]).values(
                    last_scheduled_for=schedule["next_run_at"], next_run_at=now + timedelta(seconds=int(schedule["interval_seconds"])),
                    updated_at=now))
    return created


def _entity_payload(row: dict[str, Any], tenant: str) -> dict[str, Any]:
    state = row.get("state") or {}
    if isinstance(state, dict) and state.get("alg"):
        state = open_sealed(state, tenant, "entity.state")
    return {**row, "state": state}


async def _process_dream_run(store: PostgresStore, run: dict[str, Any], *, now: datetime) -> None:
    """Claim one bounded item, compute outside SQL, and publish by CAS."""
    async with store.sessions.begin() as session:
        rows = await page_entities(session, run, limit=PAGE_SIZE)
        if not rows:
            await session.execute(update(entity_dream_runs).where(
                entity_dream_runs.c.id == run["id"], entity_dream_runs.c.lease_token == run["lease_token"],
                entity_dream_runs.c.lease_until > now).values(status="completed", lease_until=None,
                    lease_token=None, completed_at=now, updated_at=now))
            await session.execute(update(entity_dream_tenant_slots).where(
                entity_dream_tenant_slots.c.tenant_id == run["tenant_id"],
                entity_dream_tenant_slots.c.lease_token == run["lease_token"]).values(lease_until=None, lease_token=None,
                                                                                        updated_at=now))
            return
        entity = rows[0]
        rule = (await session.execute(select(entity_dream_rules).where(
            entity_dream_rules.c.id == run["rule_id"], entity_dream_rules.c.rule_version == run["rule_version"]))).mappings().one()
        item = await claim_item(session, run=run, entity_id=str(entity["id"]),
                                source_revision=int(entity["revision"]) if entity.get("revision") is not None else None,
                                source_watermark=entity.get("updated_at"), now=now)
    if item["state"] == "completed":
        return
    if await store.entity_barrier_active(str(run["space_id"]), str(entity["id"])):
        async with store.sessions.begin() as session:
            await session.execute(update(entity_dream_items).where(entity_dream_items.c.id == item["id"]).values(
                state="cancelled", lease_until=None, lease_token=None, error_code="erasure_fence"))
        return
    try:
        result = evaluate_rule(str(rule["rule_type"]), rule["definition"],
                               _entity_payload(entity, str(run["tenant_id"])), now=now,
                               source_watermark=entity.get("updated_at"))
        async with store.sessions.begin() as session:
            await commit_item(session, run_id=str(run["id"]), item_id=str(item["id"]),
                              lease_token=str(run["lease_token"]), entity_id=str(entity["id"]), result=result,
                              next_cursor=str(entity["id"]), now=now)
    except DreamLeaseLost:
        logging.getLogger(__name__).info("Dream lease lost before publish", extra={"run_id": str(run["id"])})
    except (ValueError, TypeError, KeyError) as exc:
        attempts = int(item.get("attempts") or 1)
        terminal = attempts >= MAX_ATTEMPTS
        async with store.sessions.begin() as session:
            await session.execute(update(entity_dream_items).where(
                entity_dream_items.c.id == item["id"], entity_dream_items.c.lease_token == run["lease_token"]
            ).values(state="failed" if terminal else "queued", error_code=type(exc).__name__,
                     lease_until=None, lease_token=None))
            await session.execute(update(entity_dream_runs).where(
                entity_dream_runs.c.id == run["id"], entity_dream_runs.c.lease_token == run["lease_token"]
            ).values(status="failed" if terminal else "queued",
                     next_due_at=now + timedelta(seconds=retry_delay(attempts)),
                     lease_until=None, lease_token=None, last_error=type(exc).__name__, updated_at=now))
            await session.execute(update(entity_dream_tenant_slots).where(
                entity_dream_tenant_slots.c.tenant_id == run["tenant_id"],
                entity_dream_tenant_slots.c.lease_token == run["lease_token"]).values(
                    lease_until=None, lease_token=None, updated_at=now))


async def dream_tick(store: PostgresStore, *, worker_id: str = "worker", now: datetime | None = None) -> int:
    """Run one Dream scheduling/claim pass; safe to call from both worker branches."""
    current = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    from jm_hosted.conservation.integration import maintenance
    from jm_hosted.config import Settings
    propagated = await maintenance(store, Settings(), worker_id, current)
    await _schedule_dream_runs(store, now=current)
    async with store.sessions.begin() as session:
        runs = await claim_runs(session, worker_id=worker_id, now=current, limit=2-propagated)
    for run in runs[:2]:
        await _process_dream_run(store, run, now=current)
    return len(runs)+propagated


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
    current = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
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
        current = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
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
        finished = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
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
        async def tick() -> None:
            await run_once(store, gateway)
            engine = getattr(store, "engine", None)
            dialect_name = getattr(getattr(engine, "dialect", None), "name", None)
            if isinstance(dialect_name, str) and os.environ.get("JM_DREAM_ENABLED", "true").lower() != "false":
                await connector_dream_tick(store)
                await dream_tick(store, worker_id=os.environ.get("HOSTNAME", "worker"))
        if not sending:
            engine = getattr(store, "engine", None)
            dialect_name = getattr(getattr(engine, "dialect", None), "name", None)
            if isinstance(dialect_name, str) and os.environ.get("JM_DREAM_ENABLED", "true").lower() != "false":
                async with asyncio.TaskGroup() as group:
                    group.create_task(_poll(lambda: run_once(store, gateway), 60))
                    async def dream_phase() -> None:
                        await connector_dream_tick(store)
                        await dream_tick(store, worker_id=os.environ.get("HOSTNAME", "worker"))
                    group.create_task(_poll(dream_phase, 15))
            else:
                await _poll(tick, 60)
            return
        # Connections target a pinned IP while TLS and Host identify the original domain.
        # Two distinct domains can share that IP, so never recycle a TLS session between sends.
        limits = httpx.Limits(max_connections=4, max_keepalive_connections=0)
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5.0, limits=limits) as client:
            async with asyncio.TaskGroup() as group:
                group.create_task(_poll(lambda: _billing_tick(store, gateway), 60))
                for _ in range(4):
                    group.create_task(_poll(lambda: deliver_due(store, client=client), 1))
                if os.environ.get("JM_DREAM_ENABLED", "true").lower() != "false":
                    async def dream_phase() -> None:
                        await connector_dream_tick(store)
                        await dream_tick(store, worker_id=os.environ.get("HOSTNAME", "worker"))
                    group.create_task(_poll(dream_phase, 15))
    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
