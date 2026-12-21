"""Half-open tenant policy intervals, for dated spaces."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, timezone
from typing import TYPE_CHECKING, Any
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from jm_hosted.db.models import spaces, tenants
from jm_hosted.models import PolicyDates, Space, SpaceCreate
if TYPE_CHECKING:
    from jm_hosted.storage.postgres import PostgresStore


def contains(config: PolicyDates, day: date) -> bool:
    return ((config.effective_from is None or config.effective_from <= day)
            and (config.effective_until is None or day < config.effective_until))


def date_filter(day: date) -> ColumnElement[bool]:
    return (or_(spaces.c.effective_from.is_(None), spaces.c.effective_from <= day)
            & or_(spaces.c.effective_until.is_(None), spaces.c.effective_until > day))


def conflict(attempt: UUID, existing: str) -> HTTPException:
    return HTTPException(409, {"error": "policy_overlap", "space_ids": [str(attempt), existing]})


def check_memory(attempt: UUID, config: PolicyDates, others: Iterable[Space]) -> None:
    if config.effective_from is None and config.effective_until is None:
        return
    for other in others:
        if other.id == attempt:
            continue
        start, end = other.config.effective_from, other.config.effective_until
        if start is None and end is None:
            continue
        if end and config.effective_from and end <= config.effective_from:
            continue
        if start and config.effective_until and config.effective_until <= start:
            continue
        raise conflict(attempt, str(other.id))


def choose(matches: Iterable[Space]) -> Space:
    candidates = [s for s in matches if s.config.effective_from or s.config.effective_until]
    if not candidates:
        raise HTTPException(404, "No policy covers this date")
    if len(candidates) > 1:
        raise HTTPException(409, {"error": "ambiguous_policy", "space_ids": [str(s.id) for s in candidates]})
    return candidates[0]


def merged(config: SpaceCreate, patch: PolicyDates) -> SpaceCreate:
    values = config.model_dump() | patch.model_dump(exclude_unset=True)
    try:
        return SpaceCreate.model_validate(values)
    except ValidationError:
        raise HTTPException(422, "effective_from must precede effective_until") from None


async def check_db(session: AsyncSession, tenant: str, attempt: UUID, config: PolicyDates) -> None:
    """Caller holds the tenant row lock (SQLite reserves the writer at entry)."""
    if config.effective_from is None and config.effective_until is None:
        return
    query = select(spaces.c.id).where(spaces.c.tenant_id == tenant, spaces.c.id != str(attempt),
                                      spaces.c.deleted_at.is_(None),
                                      or_(spaces.c.effective_from.is_not(None), spaces.c.effective_until.is_not(None)))
    if config.effective_from:
        query = query.where(or_(spaces.c.effective_until.is_(None), spaces.c.effective_until > config.effective_from))
    if config.effective_until:
        query = query.where(or_(spaces.c.effective_from.is_(None), spaces.c.effective_from < config.effective_until))
    existing = await session.scalar(query.limit(1))
    if existing is not None:
        raise conflict(attempt, str(existing))


def space_from_row(row: Mapping[str, Any]) -> Space:
    # Keep scorer configuration independent of the policy calendar.
    config = dict(row["config"]) | {key: row[key] for key in PolicyDates.model_fields}
    stamp = row.get("created_at")
    if stamp is not None and stamp.tzinfo is None:  # SQLite returns UTC without its offset.
        stamp = stamp.replace(tzinfo=timezone.utc)
    return Space(id=row["id"], created_at=stamp, config=SpaceCreate.model_validate(config),
                 revision=row["revision"], evidence_policy=row["evidence_policy"])


async def resolve_db(session: AsyncSession, tenant: str, day: date) -> Space:
    query = select(spaces.c.id, spaces.c.config, spaces.c.revision, spaces.c.evidence_policy,
                   spaces.c.created_at, spaces.c.effective_from, spaces.c.effective_until).where(
        spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None), date_filter(day))
    return choose(space_from_row(dict(row)) for row in (await session.execute(query)).mappings())


async def confirm_route(session: AsyncSession, tenant: str, day: date, space_id: UUID) -> None:
    """Recheck under the receipt transaction, including replay and the post-CPU commit tail."""
    if (await resolve_db(session, tenant, day)).id != space_id:
        raise HTTPException(409, "Policy changed during scoring")
    if await session.scalar(text("SELECT 1 FROM entity_erasure_barriers WHERE space_id=:space"),
                            {"space": str(space_id)}):
        raise HTTPException(410, "Space is fenced for erasure")


async def change_dates(store: PostgresStore, tenant: str, space_id: UUID, patch: PolicyDates) -> Space:
    async with store.space_write(tenant, exclusive=True) as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())
        row = (await session.execute(select(spaces.c.id, spaces.c.config, spaces.c.revision, spaces.c.evidence_policy,
                          spaces.c.created_at, spaces.c.effective_from, spaces.c.effective_until)
               .where(spaces.c.tenant_id == tenant, spaces.c.id == str(space_id),
                      spaces.c.deleted_at.is_(None)).with_for_update())).mappings().first()
        if row is None:
            raise HTTPException(404, "Space not found")
        config = merged(space_from_row(dict(row)).config, patch)
        await check_db(session, tenant, space_id, config)
        await session.execute(update(spaces).where(spaces.c.id == str(space_id)).values(
            effective_from=config.effective_from, effective_until=config.effective_until))
        return space_from_row(dict(row)).model_copy(update={"config": config})
