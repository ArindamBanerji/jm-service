"""Erase expired preview content while preserving same-day scan capacity."""

import asyncio
import logging
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.safety.entity_keys import open_sealed
from jm_hosted.db.models import (
    expertise_scans,
    expertise_hints,
    expertise_replays,
    expertise_reviews,
    expertise_dependencies,
    expertise_capacity,
)
from jm_hosted.timing import server_now
from jm_hosted.storage.brain_queue import discard_scans, expire_sources


def touches_subject(scan: dict[str, Any], subject: str) -> bool:
    # Pending/failed attempts have no authoritative subject inventory.
    if scan["status"] != "ready":
        return True
    try:
        body = open_sealed(
            scan["payload"], scan["tenant_id"], "expertise.scan:" + scan["id"]
        )
        return any(
            subject == i["entity_id"] or subject in i.get("dependencies", ())
            for i in body["items"]
        )
    except (ValueError, KeyError, TypeError):
        return True


def purge_subject_memory(state: Any, tenant: str, sid: str, eid: str) -> None:
    rows = state.expertise_records
    scoped = [
        (key, r)
        for key, r in rows.items()
        if r["tenant_id"] == tenant and r["space_id"] == sid
    ]
    erased = {
        r["id"]
        for (kind, _), r in scoped
        if kind == expertise_hints.name and r["entity_id"] == eid
    }
    erased.update(
        r["receipt_id"]
        for (kind, _), r in scoped
        if kind == expertise_dependencies.name and r["entity_id"] == eid
    )
    for key, row in scoped:
        if key[0] == expertise_scans.name:
            if touches_subject(row, eid):
                row.update(status="expired", replay_binding=None, payload=None, request_key=None, digest="")
        elif (
            (key[0] == expertise_hints.name and row["id"] in erased)
            or (
                key[0] in (expertise_reviews.name, expertise_dependencies.name, expertise_replays.name)
                and row["receipt_id"] in erased
            )
            or (key[0] == expertise_capacity.name and row["bucket"] == eid)
        ):
            del rows[key]


async def purge_subject(session: AsyncSession, tenant: str, sid: str, eid: str) -> None:
    scope = {"tenant_id": tenant, "space_id": sid}
    deps = select(expertise_dependencies.c.receipt_id).filter_by(**scope, entity_id=eid)
    erased = (
        await session.scalars(
            select(expertise_hints.c.id)
            .filter_by(**scope)
            .where(
                or_(expertise_hints.c.entity_id == eid, expertise_hints.c.id.in_(deps))
            )
        )
    ).all()
    for table in (expertise_reviews, expertise_replays, expertise_dependencies):
        await session.execute(delete(table).where(table.c.receipt_id.in_(erased)))
    await session.execute(
        delete(expertise_hints).where(expertise_hints.c.id.in_(erased))
    )
    await session.execute(delete(expertise_capacity).filter_by(**scope, bucket=eid))
    previews = (
        await session.execute(select(expertise_scans).filter_by(**scope))
    ).mappings()
    affected = [r["id"] for r in previews if touches_subject(dict(r), eid)]
    await discard_scans(session, tenant, sid, affected)
    await session.execute(
        update(expertise_scans)
        .where(expertise_scans.c.id.in_(affected))
        .values(status="expired", replay_binding=None, payload=None, request_key=None, digest="")
    )


def revoked_source(row: dict[str, Any], sources: set[str], *, scan: bool) -> bool:
    if scan and row["status"] != "ready":
        return True
    prefix = "expertise.scan:" if scan else "expertise.hint:"
    data = open_sealed(row["payload"], row["tenant_id"], prefix + row["id"])
    return (data if scan else data["provenance"])["source_ref"] in sources


async def retract_sources(state: Any, session: AsyncSession | None, tenant: str, sid: str, sources: set[str]) -> None:
    """Remove revoked material under the policy lock, retaining only anonymous quota accounting."""
    if not sources:
        return
    scope = {"tenant_id": tenant, "space_id": sid}
    children = (expertise_reviews, expertise_replays, expertise_dependencies)
    if session is None:
        scoped = [(k, r) for k, r in state.expertise_records.items()
                  if r["tenant_id"] == tenant and r["space_id"] == sid]
        ids = {r["id"] for (kind, _), r in scoped
               if kind == expertise_hints.name and revoked_source(r, sources, scan=False)}
        for key, row in scoped:
            if key[0] == expertise_scans.name and revoked_source(row, sources, scan=True):
                row.update(status="expired", replay_binding=None, payload=None, request_key=None, digest="")
            elif ((key[0] == expertise_hints.name and row["id"] in ids)
                  or (key[0] in {t.name for t in children} and row["receipt_id"] in ids)):
                del state.expertise_records[key]
        return
    for table in (expertise_scans, expertise_hints):
        rows = (await session.execute(select(table).filter_by(**scope))).mappings()
        ids = {r["id"] for r in rows if revoked_source(dict(r), sources, scan=table is expertise_scans)}
        if table is expertise_scans:
            await discard_scans(session, tenant, sid, list(ids))
            await session.execute(update(table).where(table.c.id.in_(ids)).values(
                status="expired", replay_binding=None, payload=None, request_key=None, digest=""))
        else:
            for child in children:
                await session.execute(delete(child).where(child.c.receipt_id.in_(ids)))
            await session.execute(delete(table).where(table.c.id.in_(ids)))


async def sweep(state: Any) -> None:
    now = server_now()
    if state.store is None:
        with state.write_lock:
            expired_ids = {
                row["id"]
                for (table, _), row in state.expertise_records.items()
                if table == expertise_hints.name and row["expires_at"] <= now
            }
            for key, row in list(state.expertise_records.items()):
                if (
                    (key[0] == expertise_hints.name and row["id"] in expired_ids)
                    or (
                        key[0] in (expertise_reviews.name, expertise_replays.name, expertise_dependencies.name)
                        and row["receipt_id"] in expired_ids
                    )
                    or (key[0] == expertise_capacity.name and row["day"] < now.date())
                ):
                    del state.expertise_records[key]
                    continue
                if key[0] != expertise_scans.name or row["expires_at"] > now:
                    continue
                if row["day"] < now.date():
                    del state.expertise_records[key]
                else:
                    row.update(status="expired", replay_binding=None, payload=None)
        return
    async with state.store.sessions.begin() as session:
        if state.settings.brain_engine_enabled:
            await expire_sources(session, now)
        stale = expertise_hints.c.expires_at <= now
        for table in (expertise_reviews, expertise_replays, expertise_dependencies):
            await session.execute(
                delete(table).where(
                    table.c.receipt_id.in_(select(expertise_hints.c.id).where(stale))
                )
            )
        await session.execute(delete(expertise_hints).where(stale))
        await session.execute(
            delete(expertise_capacity).where(expertise_capacity.c.day < now.date())
        )
        expired = expertise_scans.c.expires_at <= now
        await session.execute(
            update(expertise_scans)
            .where(expired, expertise_scans.c.status != "expired")
            .values(payload=None, replay_binding=None, status="expired")
        )
        await session.execute(
            delete(expertise_scans).where(expired, expertise_scans.c.day < now.date())
        )


async def maintain(state: Any) -> None:
    while True:
        try:
            await sweep(state)
        except Exception:
            logging.getLogger(__name__).warning("Expertise retention pass failed")
        await asyncio.sleep(30)
