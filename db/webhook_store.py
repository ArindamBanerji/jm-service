"""Webhook history retention and wrapping-key rotation.

DLJ_WEBHOOK_RETENTION_DAYS defaults to 30. DLJ_WEBHOOK_PURGE_PAGE_SIZE
defaults to 256. Each page commits independently and preserves open deliveries.
For key rotation, first deploy key-ring readers on all instances, configure
WEBHOOK_ENCRYPTION_PREVIOUS_KEYS as a JSON array of old Fernet keys, and set
WEBHOOK_ENCRYPTION_KEY to the new master. Run python -m db.webhook_store
rewrap before retiring the old keys. Retain backup keys for the restore window.
"""
from __future__ import annotations

import argparse
import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import WebhookDelivery, WebhookEndpoint, WebhookEvent
from webhook_security import rewrap_secret


def _setting(name: str, default: int, maximum: int) -> int:
    value = int(os.environ.get(name, str(default)))
    if not 1 <= value <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}")
    return value


async def prune_page(sessions: async_sessionmaker[AsyncSession], cutoff: datetime, size: int) -> tuple[int, int]:
    if not 1 <= size <= 1000:
        raise ValueError("Webhook purge page size must be between 1 and 1000")
    async with sessions.begin() as session:
        expired = select(WebhookDelivery.id).where(
            WebhookDelivery.terminal_at < cutoff, WebhookDelivery.state.in_(("delivered", "dead", "cancelled"))
        ).order_by(WebhookDelivery.terminal_at, WebhookDelivery.id).limit(size)
        deliveries = await session.scalars(delete(WebhookDelivery).where(WebhookDelivery.id.in_(expired))
                                           .returning(WebhookDelivery.id).execution_options(synchronize_session=False))
        # Attempts cascade on delivery deletion. Events shared by a live endpoint survive.
        orphan = ~exists(select(WebhookDelivery.id).where(WebhookDelivery.event_id == WebhookEvent.id))
        old_events = select(WebhookEvent.id).where(WebhookEvent.created_at < cutoff, orphan
                        ).order_by(WebhookEvent.created_at, WebhookEvent.id).limit(size)
        events = await session.scalars(delete(WebhookEvent).where(WebhookEvent.id.in_(old_events), orphan)
                                       .returning(WebhookEvent.id).execution_options(synchronize_session=False))
        return len(deliveries.all()), len(events.all())


async def prune_history(sessions: async_sessionmaker[AsyncSession]) -> int:
    retention = _setting("DLJ_WEBHOOK_RETENTION_DAYS", 30, 3650)
    size = _setting("DLJ_WEBHOOK_PURGE_PAGE_SIZE", 256, 1000)
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention)
    removed = 0
    while True:
        deliveries, events = await prune_page(sessions, cutoff, size)
        removed += deliveries + events
        if deliveries < size and events < size:
            return removed


async def rewrap(sessions: async_sessionmaker[AsyncSession]) -> int:
    cursor: UUID | None = None
    count = 0
    while True:
        async with sessions.begin() as session:
            query = select(WebhookEndpoint).order_by(WebhookEndpoint.id).limit(100).with_for_update()
            if cursor is not None:
                query = query.where(WebhookEndpoint.id > cursor)
            rows = (await session.scalars(query)).all()
            if not rows:
                return count
            for row in rows:
                wrapped = rewrap_secret(row.secret_ciphertext, row.project_id)
                if wrapped != row.secret_ciphertext:
                    row.secret_ciphertext = wrapped
                    count += 1
            cursor = rows[-1].id


if __name__ == "__main__":
    from db.connection import AsyncSessionLocal
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["rewrap"])
    parser.parse_args()
    print(f"Rewrapped {asyncio.run(rewrap(AsyncSessionLocal))} webhook secrets")
