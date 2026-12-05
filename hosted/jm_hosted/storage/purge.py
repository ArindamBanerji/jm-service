"""Remove one tenant and its dependent rows in one product transaction."""
from __future__ import annotations

from typing import Any, cast

from sqlalchemy import CursorResult, delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import (api_keys, billing_accounts, billing_batches, billing_events,
    checkout_intents, decisions, deliveries, ledger_events, metadata, observations, rate_windows, spaces,
    tenants, webhook_configs)
from jm_hosted.storage.erasure import ErasureJournal, binding, event_bindings


async def lock_billing_intake(session: AsyncSession, *, purge: bool) -> None:
    # Hold through product commit so an in-flight callback cannot reinsert a
    # payload after the purge has scanned it and published its journal bindings.
    if session.get_bind().dialect.name == "postgresql":
        mode = "SHARE ROW EXCLUSIVE" if purge else "ROW EXCLUSIVE"
        await session.execute(text(f"LOCK TABLE billing_events IN {mode} MODE"))
    else:
        await session.execute(text("BEGIN IMMEDIATE"))


async def erase(session: AsyncSession, journal: ErasureJournal, tenant_id: str) -> dict[str, int]:
    await lock_billing_intake(session, purge=True)
    customer = await session.scalar(select(tenants.c.paddle_customer_id)
                                    .where(tenants.c.id == tenant_id).with_for_update())
    identifiers = {binding("customer", customer)} if customer else set()
    for kind, column, table in (
        ("customer", checkout_intents.c.customer_id, checkout_intents),
        ("transaction", checkout_intents.c.transaction_id, checkout_intents),
        ("subscription", checkout_intents.c.subscription_id, checkout_intents),
        ("subscription", billing_accounts.c.paddle_subscription_id, billing_accounts),
        ("batch", billing_batches.c.id, billing_batches),
        ("transaction", billing_batches.c.paddle_transaction_id, billing_batches),
    ):
        values = await session.scalars(select(column).where(table.c.tenant_id == tenant_id, column.is_not(None)))
        identifiers.update(binding(kind, str(value)) for value in values)
    known = await journal.remember(tenant_id, identifiers)
    counts = {billing_events.name: 0}
    last_id = None
    while True:
        page = select(billing_events.c.provider_event_id, billing_events.c.payload)
        if last_id is not None:
            page = page.where(billing_events.c.provider_event_id > last_id)
        rows = (await session.execute(page.order_by(billing_events.c.provider_event_id).limit(256))).all()
        if not rows:
            break
        matches = [row.provider_event_id for row in rows if known & event_bindings(row.payload)]
        if matches:
            removed = await session.execute(delete(billing_events).where(billing_events.c.provider_event_id.in_(matches)))
            counts[billing_events.name] += cast(CursorResult[Any], removed).rowcount
        last_id = rows[-1].provider_event_id

    receipt_ids = select(decisions.c.receipt_id).where(decisions.c.tenant_id == tenant_id)
    space_ids = select(spaces.c.id).where(spaces.c.tenant_id == tenant_id)
    hook_ids = select(webhook_configs.c.id).where(webhook_configs.c.space_id.in_(space_ids))
    obs_ids = select(observations.c.id).where(observations.c.receipt_id.in_(receipt_ids))
    key_ids = select(api_keys.c.id).where(api_keys.c.tenant_id == tenant_id)
    indirect = {
        tenants: tenants.c.id == tenant_id,
        rate_windows: rate_windows.c.key_id.in_(key_ids),
        webhook_configs: webhook_configs.c.space_id.in_(space_ids),
        ledger_events: ledger_events.c.space_id.in_(space_ids),
        observations: observations.c.receipt_id.in_(receipt_ids),
        deliveries: or_(deliveries.c.hook_id.in_(hook_ids), deliveries.c.observation_id.in_(obs_ids)),
    }
    # Reverse FK order keeps ownership joins available until the children are gone.
    for table in reversed(metadata.sorted_tables):
        if table is not billing_events:
            predicate = table.c.tenant_id == tenant_id if "tenant_id" in table.c else indirect[table]
            removed = await session.execute(delete(table).where(predicate))
            counts[table.name] = cast(CursorResult[Any], removed).rowcount
    return counts
