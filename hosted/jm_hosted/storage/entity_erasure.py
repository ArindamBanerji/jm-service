"""Scoped subject erasure barriers and FK-safe physical purge."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from sqlalchemy import CursorResult, delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import (decisions, deliveries, entity_config, entity_links,
    entity_timeline, entities, ledger_events, observations, webhook_configs, entity_hooks)
from jm_hosted.safety.audit import append
from jm_hosted.storage.erasure import ErasureJournal


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def ensure_barrier_table(session: AsyncSession) -> None:
    """Install the 020 barrier on old development databases without a migration."""
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        await session.execute(text("""CREATE TABLE IF NOT EXISTS entity_erasure_barriers (
            space_id uuid PRIMARY KEY REFERENCES spaces(id) ON DELETE CASCADE,
            entity_id uuid NOT NULL, requested_at timestamptz NOT NULL DEFAULT now())"""))
    else:
        await session.execute(text("""CREATE TABLE IF NOT EXISTS entity_erasure_barriers (
            space_id varchar(36) PRIMARY KEY, entity_id varchar(36) NOT NULL,
            requested_at timestamp NOT NULL)"""))


async def barrier(session: AsyncSession, space_id: str, entity_id: str | None = None) -> bool:
    await ensure_barrier_table(session)
    row = (await session.execute(text("SELECT entity_id FROM entity_erasure_barriers WHERE space_id=:space"),
                                 {"space": space_id})).first()
    return row is not None and (entity_id is None or str(row[0]) == entity_id)


async def purge_db(session: AsyncSession, tenant_id: str, space_id: str, entity_id: str) -> dict[str, int]:
    """Delete subject-owned rows while preserving shared space aggregates and quota."""
    receipt_ids = select(decisions.c.receipt_id).where(
        decisions.c.tenant_id == tenant_id, decisions.c.space_id == space_id,
        decisions.c.entity_id == entity_id)
    observation_ids = select(observations.c.id).where(observations.c.receipt_id.in_(receipt_ids))
    hook_ids = select(webhook_configs.c.id).where(webhook_configs.c.space_id == space_id)
    counts: dict[str, int] = {}
    ordered = (
        (deliveries, deliveries.c.observation_id.in_(observation_ids) & deliveries.c.hook_id.in_(hook_ids)),
        (entity_hooks, entity_hooks.c.entity_id == entity_id),
        (ledger_events, ledger_events.c.receipt_id.in_(receipt_ids)),
        (observations, observations.c.receipt_id.in_(receipt_ids)),
        (entity_timeline, entity_timeline.c.entity_id == entity_id),
        (entity_config, entity_config.c.entity_id == entity_id),
        (entity_links, (entity_links.c.source_entity_id == entity_id) | (entity_links.c.target_entity_id == entity_id)),
        (decisions, decisions.c.receipt_id.in_(receipt_ids)),
        (entities, (entities.c.id == entity_id) & (entities.c.tenant_id == tenant_id) &
                   ((entities.c.space_id == space_id) | entities.c.space_id.is_(None))),
    )
    for table, predicate in ordered:
        result = await session.execute(delete(table).where(predicate))
        counts[table.name] = int(cast(CursorResult[Any], result).rowcount or 0)
    return counts


async def erase_db(store: Any, tenant_id: str, entity_id: UUID, *, replay: bool = False) -> dict[str, int]:
    """Run the two-phase barrier/journal/purge protocol."""
    tenant_id = str(UUID(tenant_id)); entity_text = str(entity_id)
    journal: ErasureJournal = store.deletion_journal()
    async with store.space_write(tenant_id) as session:
        await ensure_barrier_table(session)
        row = (await session.execute(select(entities).where(
            entities.c.tenant_id == tenant_id, entities.c.id == entity_text).with_for_update())).mappings().first()
        if row is None:
            raise HTTPException(404, "Entity not found")
        space_id = str(row["space_id"] or "")
        if not space_id:
            raise HTTPException(409, "Entity is not attached to a space")
        existing = (await session.execute(text("SELECT entity_id FROM entity_erasure_barriers WHERE space_id=:space"),
                                           {"space": space_id})).first()
        if existing is not None and str(existing[0]) != entity_text:
            raise HTTPException(409, "Another entity erasure is active for this space")
        if existing is None:
            await session.execute(text("INSERT INTO entity_erasure_barriers(space_id,entity_id,requested_at) VALUES (:space,:entity,:at)"),
                                   {"space": space_id, "entity": entity_text, "at": _now()})
    await journal.request_entity(tenant_id, space_id, entity_text)
    async with store.space_write(tenant_id) as session:
        await ensure_barrier_table(session)
        counts = await purge_db(session, tenant_id, space_id, entity_text)
        await append(session, tenant_id, "ENTITY_ERASE", object_id=str(uuid4()))
        await session.execute(text("DELETE FROM entity_erasure_barriers WHERE space_id=:space"), {"space": space_id})
    if not replay:
        await journal.complete_entity(tenant_id, space_id, entity_text)
    return counts


def erase_memory(request: Request, tenant: str, entity_id: UUID) -> bool:
    """Synchronous equivalent used by the deterministic in-memory API fixture."""
    barriers: dict[tuple[str, UUID], UUID] = getattr(request.app.state, "entity_erasure_barriers", {})
    request.app.state.entity_erasure_barriers = barriers
    key = (tenant, entity_id)
    row = request.app.state.entities.get(key)
    if row is None:
        if key in getattr(request.app.state, "retired_entity_keys", set()):
            return False
        raise HTTPException(404, "Entity not found")
    space_id = row.get("space_id")
    if space_id is None:
        # Legacy entities created before subject-scoped spaces still receive
        # physical deletion and a local tombstone, but cannot participate in
        # a space barrier or score-side fence.
        request.app.state.entities.pop(key, None)
        request.app.state.entity_timeline.pop(key, None)
        for link_id, link in list(request.app.state.entity_links.items()):
            if link.get("tenant_id") == tenant and (link.get("source_entity_id") == entity_id or link.get("target_entity_id") == entity_id):
                request.app.state.entity_links.pop(link_id, None)
        return True
    space_key = (tenant, UUID(str(space_id)))
    active = barriers.get(space_key)
    if active is not None and active != entity_id:
        raise HTTPException(409, "Another entity erasure is active for this space")
    barriers[space_key] = entity_id
    try:
        receipt_ids = {rid for rid, decision in request.app.state.decisions.items()
                       if getattr(decision, "tenant", None) == tenant and getattr(decision, "entity_id", None) == entity_id}
        for rid in receipt_ids:
            request.app.state.decisions.pop(rid, None)
            request.app.state.finals.pop(rid, None)
            for key2 in list(request.app.state.observations):
                if key2[0] == rid: request.app.state.observations.pop(key2, None)
            for key2, saved in list(request.app.state.scores.items()):
                response = saved.get("response")
                if getattr(response, "receipt_id", None) == rid: request.app.state.scores.pop(key2, None)
        request.app.state.entity_timeline.pop((tenant, entity_id), None)
        for link_id, link in list(request.app.state.entity_links.items()):
            if link.get("tenant_id") == tenant and (link.get("source_entity_id") == entity_id or link.get("target_entity_id") == entity_id):
                request.app.state.entity_links.pop(link_id, None)
        for config_key in list(request.app.state.entity_configs):
            if config_key[0] == entity_id: request.app.state.entity_configs.pop(config_key, None)
        for hook_key, hook in list(request.app.state.entity_hooks.items()):
            if hook.get("entity_id") == entity_id: request.app.state.entity_hooks.pop(hook_key, None)
        request.app.state.entities.pop(key, None)
        request.app.state.retired_entity_keys = getattr(request.app.state, "retired_entity_keys", set()) | {key}
        return True
    finally:
        barriers.pop(space_key, None)
