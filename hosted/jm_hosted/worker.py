"""Single-replica billing outbox worker."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from cryptography.fernet import Fernet
from dakshineshwari_common.egress import no_egress
import httpx
from sqlalchemy import delete, select, update

from jm_hosted.billing.metering import min_charge_cents, reconcile_quarantine, seal_month, submit_batch
from jm_hosted.billing.paddle import PaddleGateway, process_event_safely
from jm_hosted.db.models import billing_batches, billing_events, deliveries, monthly_usage, public_rate_windows, webhook_configs
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.webhook_destination import public_destination


async def run_once(store: PostgresStore, gateway: PaddleGateway | None = None) -> None:
    now = datetime.now(timezone.utc)
    async with store.sessions.begin() as session:
        await session.execute(delete(public_rate_windows).where(
            public_rate_windows.c.minute < now - timedelta(days=1)))
    async with store.sessions() as session:
        pending_events = (await session.execute(select(billing_events.c.provider_event_id)
            .where(billing_events.c.processed_at.is_(None)).order_by(billing_events.c.received_at).limit(100))).scalars().all()
    for event_id in pending_events:
        await process_event_safely(store, event_id, gateway)
    async with store.sessions() as session:
        closed = (await session.execute(select(monthly_usage.c.tenant_id, monthly_usage.c.month)
            .where(monthly_usage.c.month < now.date().replace(day=1))
            .order_by(monthly_usage.c.tenant_id, monthly_usage.c.month))).all()
    for tenant_id, month in closed:
        try:
            await seal_month(store, tenant_id, month,
                             minimum_cents=min_charge_cents(), now=now)
        except ValueError:
            continue
    if no_egress():
        return
    if gateway is None:
        gateway = PaddleGateway()
    # A previous billing worker may have died after marking an attempted charge.
    async with store.sessions.begin() as session:
        await session.execute(update(billing_batches).where(billing_batches.c.state == "submitting")
                              .values(state="quarantined"))
    async with store.sessions() as session:
        uncertain = (await session.execute(select(billing_batches.c.tenant_id, billing_batches.c.id)
            .where(billing_batches.c.state == "quarantined").limit(100))).all()
    for tenant_id, batch_id in uncertain:
        try:
            await reconcile_quarantine(store, tenant_id, batch_id, gateway)
        except ValueError:
            continue
    async with store.sessions() as session:
        ready = (await session.execute(select(billing_batches.c.tenant_id, billing_batches.c.id)
            .where(billing_batches.c.state == "sealed")
            .order_by(billing_batches.c.tenant_id, billing_batches.c.month).limit(100))).all()
    product_id = os.environ.get("PADDLE_USAGE_PRODUCT_ID", "")
    if product_id:
        for tenant_id, batch_id in ready:
            try:
                await submit_batch(store, tenant_id, batch_id, gateway, product_id)
            except ValueError:
                continue
    await deliver_due(store)


RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30),
                timedelta(hours=2), timedelta(hours=12))


def _hook_fernet() -> Fernet:
    key = os.environ.get("HOOK_ENCRYPTION_KEY", "")
    if not key:
        raise RuntimeError("HOOK_ENCRYPTION_KEY required")
    return Fernet(key.encode())


async def _send(row: dict[str, Any], timestamp: str) -> int:
    target, address = await asyncio.to_thread(public_destination, row["url"])
    body = json.dumps(row["payload"], separators=(",", ":"), sort_keys=True).encode()
    secret = _hook_fernet().decrypt(bytes(row["secret_ciphertext"]))
    signature = hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    headers = {"Host": target.netloc.decode("ascii"), "X-JM-Event-ID": str(row["id"]),
               "X-JM-Timestamp": timestamp, "X-JM-Signature": "sha256=" + signature,
               "Content-Type": "application/json"}
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5.0) as client:
        async with client.stream("POST", target.copy_with(host=address), content=body, headers=headers,
                                 extensions={"sni_hostname": target.raw_host.decode("ascii")}) as response:
            return response.status_code


async def deliver_due(store: PostgresStore, *, now: datetime | None = None) -> int:
    """Lease one row per send. The monotonic attempt number fences completion."""
    if no_egress():
        return 0
    current = now or datetime.now(timezone.utc)
    abandoned = (deliveries.c.state == "sending") & (deliveries.c.lease_until <= current)
    async with store.sessions.begin() as session:
        await session.execute(update(deliveries).where(
            (deliveries.c.state == "pending") | abandoned,
            deliveries.c.hook_id.in_(select(webhook_configs.c.id).where(webhook_configs.c.active.is_(False)))
        ).values(state="cancelled", lease_until=None))
        await session.execute(update(deliveries).where(abandoned, deliveries.c.attempts > len(RETRY_DELAYS))
                              .values(state="dead_letter", lease_until=None))
    delivered = 0
    for _ in range(100):
        current = now or datetime.now(timezone.utc)
        send_deadline = asyncio.get_running_loop().time() + 10
        due = (((deliveries.c.state == "pending") & (deliveries.c.due_at <= current)) |
               ((deliveries.c.state == "sending") & (deliveries.c.lease_until <= current)))
        async with store.sessions.begin() as session:
            row = (await session.execute(select(deliveries, webhook_configs.c.url,
                webhook_configs.c.secret_ciphertext).join(webhook_configs, webhook_configs.c.id == deliveries.c.hook_id)
                .where(webhook_configs.c.active.is_(True), due, deliveries.c.attempts <= len(RETRY_DELAYS))
                .order_by(deliveries.c.due_at, deliveries.c.id)
                .with_for_update(of=deliveries, skip_locked=True).limit(1))).mappings().first()
            if row is None:
                break
            attempt = int(row["attempts"]) + 1
            lease = current + timedelta(seconds=30)
            owned = (await session.execute(update(deliveries).where(deliveries.c.id == row["id"],
                due, deliveries.c.attempts == row["attempts"]).values(state="sending", attempts=attempt,
                lease_until=lease).returning(deliveries.c.id))).scalar_one_or_none()
            if owned is None:
                continue
        try:
            async with asyncio.timeout_at(send_deadline):
                status = await _send(dict(row), current.isoformat())
        except (OSError, httpx.HTTPError):
            status = 503
        except ValueError:
            # Unsafe destinations are terminal. DNS/network failures above can recover.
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


async def main() -> None:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError("DATABASE_URL required")
    store = PostgresStore(url)
    try:
        gateway = None if no_egress() else PaddleGateway()
        while True:
            await run_once(store, gateway)
            await asyncio.sleep(60)
    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
