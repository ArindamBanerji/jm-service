"""Remove one tenant and its dependent rows in one product transaction."""
from __future__ import annotations

from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, inspect, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import (billing_accounts, billing_batches, billing_events,
    checkout_intents, event_binding_index, decisions, deliveries, ledger_events, metadata, observations, retired_subscriptions, spaces,
    tenants, webhook_configs, entities, entity_timeline, entity_links, entity_config, entity_memory,
    entity_maps, entity_write_windows, entity_epochs, entity_checkpoints, entity_hooks)
from jm_hosted.storage.erasure import ErasureJournal, binding


async def lock_lifecycle(session: AsyncSession, tenant_id: str, *, erasing: bool = False) -> None:
    """Let normal space writers overlap, but finish them before erasure takes row locks."""
    if session.get_bind().dialect.name == "postgresql":
        identity = func.hashtextextended(func.concat("jm/lifecycle/", func.current_schema(), "/", tenant_id), 0)
        lock = func.pg_advisory_xact_lock if erasing else func.pg_advisory_xact_lock_shared
        await session.execute(select(lock(identity)))


async def lock_billing_intake(session: AsyncSession, *, purge: bool) -> None:
    # Hold through product commit so an in-flight callback cannot reinsert a
    # payload after the purge has scanned it and published its journal bindings.
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(text("LOCK TABLE billing_events IN SHARE ROW EXCLUSIVE MODE" if purge
                                   else "LOCK TABLE billing_events IN ROW EXCLUSIVE MODE"))
    else:
        await session.execute(text("BEGIN IMMEDIATE"))


async def erase(session: AsyncSession, journal: ErasureJournal, tenant_id: str) -> dict[str, int]:
    await lock_lifecycle(session, tenant_id, erasing=True)
    await lock_billing_intake(session, purge=True)
    customer = await session.scalar(select(tenants.c.paddle_customer_id)
                                    .where(tenants.c.id == tenant_id).with_for_update())
    identifiers = {binding("customer", customer)} if customer else set()
    for kind, column, table in (
        ("customer", checkout_intents.c.customer_id, checkout_intents),
        ("transaction", checkout_intents.c.transaction_id, checkout_intents),
        ("subscription", checkout_intents.c.subscription_id, checkout_intents),
        ("subscription", retired_subscriptions.c.subscription_id, retired_subscriptions),
        ("subscription", billing_accounts.c.paddle_subscription_id, billing_accounts),
        ("batch", billing_batches.c.id, billing_batches),
        ("transaction", billing_batches.c.paddle_transaction_id, billing_batches),
    ):
        values = await session.scalars(select(column).where(table.c.tenant_id == tenant_id, column.is_not(None)))
        identifiers.update(binding(kind, str(value)) for value in values)
    known = await journal.remember(tenant_id, identifiers)
    counts = {billing_events.name: 0}
    # Remove the tenant's legacy FK holders before deleting their cancellation events.
    batches = await session.execute(delete(billing_batches).where(billing_batches.c.tenant_id == tenant_id))
    counts[billing_batches.name] = cast(CursorResult[Any], batches).rowcount
    digests = sorted(known)
    for start in range(0, len(digests), 256):
        matching = select(event_binding_index.c.event_id).where(
            event_binding_index.c.digest.in_(digests[start:start + 256]))
        removed = await session.execute(delete(billing_events).where(billing_events.c.provider_event_id.in_(matching)))
        counts[billing_events.name] += cast(CursorResult[Any], removed).rowcount

    receipt_ids = select(decisions.c.receipt_id).where(decisions.c.tenant_id == tenant_id)
    space_ids = select(spaces.c.id).where(spaces.c.tenant_id == tenant_id)
    entity_ids = select(entities.c.id).where(entities.c.tenant_id == tenant_id)
    hook_ids = select(webhook_configs.c.id).where(webhook_configs.c.space_id.in_(space_ids))
    obs_ids = select(observations.c.id).where(observations.c.receipt_id.in_(receipt_ids))
    indirect = {
        tenants: tenants.c.id == tenant_id,
        webhook_configs: webhook_configs.c.space_id.in_(space_ids),
        ledger_events: ledger_events.c.space_id.in_(space_ids),
        observations: observations.c.receipt_id.in_(receipt_ids),
        deliveries: or_(deliveries.c.hook_id.in_(hook_ids), deliveries.c.observation_id.in_(obs_ids)),
        entity_timeline: entity_timeline.c.entity_id.in_(entity_ids),
        entity_config: or_(entity_config.c.entity_id.in_(entity_ids),
                           entity_config.c.space_id.in_(space_ids)),
        entity_maps: entity_maps.c.space_id.in_(space_ids),
        entity_memory: entity_memory.c.space_id.in_(space_ids),
        entity_epochs: entity_epochs.c.space_id.in_(space_ids),
        entity_checkpoints: entity_checkpoints.c.space_id.in_(space_ids),
        entity_hooks: entity_hooks.c.space_id.in_(space_ids),
        entity_write_windows: entity_write_windows.c.tenant_id == tenant_id,
    }
    # Agent partitions reference both map and epoch; remove these children first.
    from jm_hosted.conservation.partitions import parts
    if await session.run_sync(lambda sync: inspect(sync.connection()).has_table("agent_partitions")):
        result = await session.execute(delete(parts).where(parts.c.tenant_id == tenant_id))
        partitions_removed = cast(CursorResult[Any], result).rowcount
        if partitions_removed:
            counts["agent_partitions"] = partitions_removed
    # Reverse FK order keeps ownership joins available until the children are gone.
    for table in reversed(metadata.sorted_tables):
        # Their tenant/job foreign keys cascade on tenant deletion even on rollback.
        if (not session.info.get("brain_engine_enabled") and table.name in
                {"brain_jobs", "brain_sources", "brain_scan_keys", "brain_jobs_archive", "brain_scan_budget"}):
            continue
        if table is not billing_events and table is not billing_batches:
            predicate = table.c.tenant_id == tenant_id if "tenant_id" in table.c else indirect[table]
            removed = await session.execute(delete(table).where(predicate))
            counts[table.name] = cast(CursorResult[Any], removed).rowcount
    # The barrier is intentionally created by the erasure lane on old 020
    # databases, so it is not part of the static metadata graph.
    if await session.run_sync(lambda sync: inspect(sync.get_bind()).has_table("entity_erasure_barriers")):
        removed = await session.execute(text("DELETE FROM entity_erasure_barriers WHERE space_id IN (SELECT id FROM spaces WHERE tenant_id=:tenant)"),
                                        {"tenant": tenant_id})
        counts["entity_erasure_barriers"] = cast(CursorResult[Any], removed).rowcount
    return counts
