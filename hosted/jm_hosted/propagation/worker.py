"""Claim one propagation page through the shared Dream tenant slot."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import Insert as PgInsert
from sqlalchemy.dialects.sqlite import Insert as SqliteInsert
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from jm_hosted.db.models import entity_dream_tenant_slots as slots
from jm_hosted.scoring.epochs import active_epoch
from jm_hosted.storage.entity_dream import DreamLeaseLost, LEASE_SECONDS, retry_delay
from .engine import Fields, admitted, apply_page
from .schema_027 import work


async def claim(s: AsyncSession, worker: str) -> tuple[str, str] | None:
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    ready = work.c.status.in_(("queued", "running")) & (work.c.due_at <= now)
    candidate = (
        (
            await s.execute(
                select(work)
                .outerjoin(slots, slots.c.tenant_id == work.c.tenant_id)
                .where(ready, slots.c.lease_until.is_(None) | (slots.c.lease_until <= now))
                .order_by(slots.c.last_served_at.nullsfirst(), work.c.due_at, work.c.id)
                .limit(1)
            )
        )
        .mappings()
        .first()
    )
    if candidate is None:
        return None
    tenant = candidate["tenant_id"]
    if not await admitted(s, tenant, candidate["space_id"]):
        await s.execute(
            update(work)
            .where(work.c.id == candidate["id"], ready)
            .values(due_at=now + timedelta(seconds=LEASE_SECONDS))
        )
        return None
    token = str(uuid4())
    until = now + timedelta(seconds=LEASE_SECONDS)
    values = dict(worker_id=worker, lease_token=token, lease_until=until, last_served_at=now, updated_at=now)
    # Atomic first acquisition also competes with the existing Dream scheduler.
    stmt: PgInsert | SqliteInsert = (
        PgInsert(slots) if s.get_bind().dialect.name == "postgresql" else SqliteInsert(slots)
    )
    acquired = await s.scalar(
        stmt.values(tenant_id=tenant, **values)
        .on_conflict_do_update(
            index_elements=[slots.c.tenant_id],
            set_=values,
            where=slots.c.lease_until.is_(None) | (slots.c.lease_until <= now),
        )
        .returning(slots.c.tenant_id)
    )
    if acquired is None:
        return None
    claimed = await s.scalar(
        update(work)
        .where(work.c.id == candidate["id"], ready)
        .values(status="running", lease_token=token, due_at=until)
        .returning(work.c.id)
    )
    if claimed is None:
        raise DreamLeaseLost("claim raced")
    return str(claimed), token


async def process(s: AsyncSession, event: str, token: str, fields: Fields) -> None:
    """One transaction per page. Lease loss must roll back the caller transaction."""
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    scope = (await s.execute(select(work.c.tenant_id, work.c.space_id).where(work.c.id == event))).first()
    if scope is None or not await admitted(s, scope.tenant_id, scope.space_id):
        raise DreamLeaseLost("space admission fenced")
    chain = (
        (
            await s.execute(
                select(work)
                .where(
                    work.c.id == event,
                    work.c.status == "running",
                    work.c.lease_token == token,
                    work.c.due_at > now,
                )
                .with_for_update()
            )
        )
        .mappings()
        .first()
    )
    if chain is None:
        raise DreamLeaseLost("work lease lost")
    tenant, space = chain["tenant_id"], chain["space_id"]
    owned = (slots.c.tenant_id == tenant, slots.c.lease_token == token)
    async with s.begin_nested():
        if not await s.scalar(
            select(slots.c.tenant_id).where(*owned, slots.c.lease_until > now).with_for_update()
        ):
            raise DreamLeaseLost("tenant lease lost")
        epoch = await active_epoch(s, space)
        if chain["epoch"] != (epoch["epoch"] if epoch else 0):
            await s.execute(
                update(work).where(work.c.id == event).values(status="cancelled", lease_token=None)
            )
        else:
            try:
                async with s.begin_nested():
                    await apply_page(s, chain, fields)
                    await s.execute(update(work).where(work.c.id == event).values(due_at=now))
            except (ValueError, HTTPException, OperationalError) as exc:
                if isinstance(exc, OperationalError) and exc.connection_invalidated:
                    raise
                attempts = chain["attempts"] + 1
                retry = isinstance(exc, OperationalError) and attempts < 5
                await s.execute(
                    update(work)
                    .where(work.c.id == event)
                    .values(
                        status="queued" if retry else "failed",
                        attempts=attempts,
                        lease_token=None,
                        due_at=now + timedelta(seconds=retry_delay(attempts)),
                    )
                )
        finished = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        released = await s.scalar(
            update(slots)
            .where(*owned, slots.c.lease_until > finished)
            .values(lease_until=finished, lease_token=None)
            .returning(slots.c.tenant_id)
        )
        if released is None:
            raise DreamLeaseLost("lease expired during page")


async def replay_failed(s: AsyncSession, tenant: str, space: str, event: str) -> bool:
    """Owner-authorized join hook. Reuse the original manifest and committed cursor."""
    if not await admitted(s, tenant, space):
        return False
    found = await s.scalar(
        update(work)
        .where(
            work.c.tenant_id == tenant,
            work.c.space_id == space,
            work.c.id == event,
            work.c.status == "failed",
        )
        .values(status="queued", attempts=0, lease_token=None, due_at=datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        .returning(work.c.id)
    )
    return found is not None
