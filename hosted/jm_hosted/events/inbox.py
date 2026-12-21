"""Generic webhook intake using the revision 030 connector inbox."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import String, column, func, insert, select, table, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.middleware.errors import RateLimited
from jm_hosted.db.models import json_type, timestamp, uuid_type
from jm_hosted.events import DEFAULT_MAPPING, EventNormalizer
from jm_hosted.dream.scheduler import DreamScheduler
from jm_hosted.safety.entity_keys import open_sealed, seal

configs = table("connector_config", column("id", uuid_type), column("tenant_id", uuid_type),
                column("space_id", uuid_type), column("provider", String), column("mode", String),
                column("config", json_type))
events = table("connector_events", column("id", uuid_type), column("tenant_id", uuid_type),
               column("connector_id", uuid_type), column("source_id", String), column("event_key", String),
               column("event_type", String), column("admitted_at", timestamp), column("status", String),
               column("payload", json_type))


async def config(session: AsyncSession, tenant: str) -> Any:
    return (await session.execute(select(configs).where(
        configs.c.tenant_id == tenant, configs.c.provider == "webhook", configs.c.space_id.is_(None)
    ))).mappings().one_or_none()


async def save_config(session: AsyncSession, tenant: str, row: Any, value: dict[str, Any]) -> str:
    if row is None:
        identifier = str(uuid4())
        await session.execute(insert(configs).values(id=identifier, tenant_id=tenant,
                                                     provider="webhook", mode="live", config=value))
        return identifier
    await session.execute(update(configs).where(configs.c.tenant_id == tenant, configs.c.id == row["id"])
                          .values(config=value))
    return str(row["id"])


def normalize(payload: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
    identifier = str(uuid4())
    try:
        shape = EventNormalizer(mapping).normalize(payload, identifier)
    except (TypeError, ValueError, KeyError, OverflowError) as exc:
        raise HTTPException(422, f"Event could not be normalized: {exc}") from exc
    return {"event_id": identifier, "normalized_shape": shape,
            "entity_hints_found": len(shape["entity_hints"]), "factors_extracted": len(shape["factors"])}


async def receive(session: AsyncSession, tenant: str, payload: dict[str, Any], key: str | None,
                  digest: bytes, now: datetime, limit: int | None) -> tuple[dict[str, Any], bool]:
    row = await config(session, tenant)
    saved = row["config"] if row else {}
    connector = str(row["id"]) if row else await save_config(session, tenant, None, {})
    scope = (events.c.tenant_id == tenant, events.c.connector_id == connector)
    key_hash = hashlib.sha256(key.encode()).hexdigest() if key is not None else None
    if key_hash is not None:
        existing = (await session.execute(select(events.c.id, events.c.payload).where(
            *scope, events.c.source_id == key_hash, events.c.admitted_at > now - timedelta(days=1)
        ).limit(1))).mappings().first()
        if existing is not None:
            stored = open_sealed(existing["payload"], tenant, f"webhook:{existing['id']}")
            if stored["digest"] != digest.hex():
                raise HTTPException(409, "Idempotency-Key already used for a different event")
            return dict(stored["response"]), True
    count = await session.scalar(select(func.count()).select_from(events).where(
        *scope, events.c.admitted_at > now - timedelta(minutes=1)))
    if limit is not None and (count or 0) >= limit:
        raise RateLimited("Event rate limit exceeded")
    response = normalize(payload, saved.get("mapping", DEFAULT_MAPPING))
    event_id = response["event_id"]
    body = seal({"digest": digest.hex(), "response": response}, tenant, f"webhook:{event_id}")
    await session.execute(insert(events).values(id=event_id, tenant_id=tenant, connector_id=connector,
                          event_key=event_id, source_id=key_hash or event_id, admitted_at=now,
                          event_type=response["normalized_shape"]["event_type"], payload=body, status="received"))
    return response, False


async def stats(session: AsyncSession, tenant: str, now: datetime) -> dict[str, Any]:
    row = await config(session, tenant)
    scope = (events.c.tenant_id == tenant, events.c.connector_id == (row["id"] if row else None))
    groups = await session.execute(select(events.c.event_type, func.count()).where(*scope)
                                   .group_by(events.c.event_type))
    counts = {str(kind): int(count) for kind, count in groups}
    recent = await session.scalar(select(func.count()).select_from(events).where(
        *scope, events.c.admitted_at >= now - timedelta(days=1)))
    last = await session.scalar(select(func.max(events.c.admitted_at)).where(*scope))
    if last and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return {"total_received": sum(counts.values()), "last_24h": recent,
            "by_type_counts": counts, "last_event_at": last.isoformat() if last else None}


async def pending_events(session: AsyncSession, tenant: str,
                         allowed: Callable[[str | None, str | None], bool]) -> list[dict[str, Any]]:
    row = await config(session, tenant)
    if row is None:
        return []
    query = select(events.c.id, events.c.payload).where(
        events.c.tenant_id == tenant, events.c.connector_id == row["id"], events.c.status == "received"
    ).order_by(events.c.admitted_at, events.c.id)
    pending: list[dict[str, Any]] = []
    stream = await session.stream(query.execution_options(yield_per=100))
    try:
        async for identifier, payload in stream:
            event = open_sealed(payload, tenant, f"webhook:{identifier}")["response"]["normalized_shape"]
            if allowed(event.get("category"), event.get("space_id")):
                pending.append(event)
                if len(pending) == 100:
                    break
    finally:
        await stream.close()
    return pending


async def acknowledge(session: AsyncSession, tenant: str, identifiers: list[str]) -> None:
    if identifiers:
        await session.execute(update(events).where(events.c.tenant_id == tenant,
                              events.c.id.in_(identifiers), events.c.status == "received").values(status="processed"))


async def run_cycle(store: Any, tenant: str, scheduler: DreamScheduler) -> dict[str, Any]:
    # Generic events can omit a space and category. In that case any active
    # tenant closure holds the event until the source can be disambiguated.
    from jm_hosted.storage.flows import _regime_events, _qualification_records
    async with store.space_write(tenant, exclusive=True) as session:
        regime = _regime_events.c
        closed = {(str(space), str(category) if category else None)
                  for space, category in await session.execute(select(regime.space_id, regime.category)
                      .where(regime.tenant_id == tenant, regime.resolved_at.is_(None)))}
        q = _qualification_records.c
        latest = select(q.space_id, q.status, q.metrics, func.row_number().over(
            partition_by=q.space_id, order_by=(q.started_at.desc(), q.id.desc())).label("position")
        ).where(q.tenant_id == tenant, q.status.in_(("failed", "running", "expired", "passed"))).subquery()
        for space, metrics in await session.execute(select(latest.c.space_id, latest.c.metrics).where(
            latest.c.position == 1, latest.c.status != "passed")):
            categories = metrics.keys() if isinstance(metrics, dict) and metrics else [None]
            closed.update((str(space), category) for category in categories)
        original_gate = scheduler.worker.conservation_gate

        def gate(category: str | None = None, space_id: str | None = None) -> bool:
            return not any((space_id is None or space_id == space)
                           and (category is None or name is None or category == name)
                           for space, name in closed) and scheduler.worker._gate_is_open(
                               original_gate, category, space_id)

        pending = await pending_events(session, tenant, gate)
        scheduler.worker.conservation_gate = gate
        try:
            result = scheduler.trigger(events=pending or None)
        finally:
            scheduler.worker.conservation_gate = original_gate
        completed = [event["event_id"] for event in pending
                     if event["event_id"] in scheduler.worker.processed_event_ids]
        await acknowledge(session, tenant, completed)
        return result


async def due_tenants(session: AsyncSession, now: datetime) -> list[str]:
    # Match the scheduler defaults across restarts, using the oldest pending admission.
    groups = select(events.c.tenant_id).join(configs, configs.c.id == events.c.connector_id).where(
        configs.c.provider == "webhook", events.c.status == "received").group_by(events.c.tenant_id)
    groups = groups.having((func.count() >= 50) | (func.min(events.c.admitted_at) <= now - timedelta(hours=1)))
    return [str(key) for key in await session.scalars(groups.order_by(func.min(events.c.admitted_at)))]
