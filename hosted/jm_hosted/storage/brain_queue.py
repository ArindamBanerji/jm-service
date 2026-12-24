"""Transactional queue storage. A lease owns one attempt; only its holder can commit."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import (
    brain_jobs as jobs,
    brain_jobs_archive as archive,
    brain_scan_budget as budgets,
    brain_sources as sources,
    expertise_scans as scans,
    metadata,
)
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.timing import server_now

Job = dict[str, Any]
ADAPTER_LIMITS = {"webhook": 5, "llm": 10}
SCAN_LIMITS = {"free": 0, "starter": 5, "pro": 100, "business": 100, "enterprise": None}
MAINTENANCE = {"archive_old_jobs", "cleanup_stale_hints"}


def upsert(session: AsyncSession) -> Any:
    return pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert


async def reserve_budget(session: AsyncSession, tenant: str, period: date, tier: str, *, units: int = 1) -> None:
    from jm_hosted.middleware.errors import RateLimited
    from jm_hosted.billing.tiers import next_month

    limit = SCAN_LIMITS.get(tier, 0)
    if limit is None or 0 < units <= limit:
        stmt = upsert(session)(budgets).values(tenant_id=tenant, period=period, used=units)
        update_values = {"used": budgets.c.used + units}
        if limit is None:
            stmt = stmt.on_conflict_do_update(index_elements=["tenant_id", "period"], set_=update_values)
        else:
            stmt = stmt.on_conflict_do_update(index_elements=["tenant_id", "period"],
                                              set_=update_values,
                                              where=budgets.c.used + units <= limit)
        used = await session.scalar(
            stmt.returning(budgets.c.used)
        )
        if used is not None:
            return
    raise RateLimited(
        "Monthly expertise scan limit reached",
        max(
            1,
            int(
                (datetime.combine(next_month(period), time.min, timezone.utc) - server_now()).total_seconds()
            ),
        ),
    )


async def release(session: AsyncSession, job: Mapping[str, Any]) -> None:
    if job["period"] is not None:
        # Only refund calls which never crossed the dispatch barrier. Delivery after
        # that point may be ambiguous even if the worker timed out or restarted.
        payload = await session.scalar(select(jobs.c.payload).filter_by(id=job["id"]).with_for_update())
        attempted = int((payload or {}).get("dispatched_calls", 0))
        units = 2 if job["adapter"] == "llm" else 1
        await session.execute(
            update(budgets)
            .filter_by(tenant_id=job["tenant_id"], period=job["period"])
            .values(used=budgets.c.used - (units - attempted))
        )


async def discard_scans(session: AsyncSession, tenant: str, space: str, ids: list[str] | None = None) -> None:
    """Called inside the space deletion, subject erasure or source-revocation transaction."""
    if not session.info.get("brain_engine_enabled"):
        return
    scoped = select(jobs).filter_by(tenant_id=tenant, space_id=space)
    if ids is not None:
        scoped = scoped.where(jobs.c.id.in_(ids))
    for row in (await session.execute(scoped.order_by(jobs.c.id).with_for_update())).mappings():
        if row["status"] in ("pending", "running"):
            await release(session, dict(row))
        await session.execute(delete(jobs).filter_by(id=row["id"]))
    if ids is None:
        await session.execute(delete(archive).filter_by(tenant_id=tenant, space_id=space))
    else:
        await session.execute(
            delete(archive).filter_by(tenant_id=tenant, space_id=space).where(archive.c.id.in_(ids))
        )


class BrainQueue:
    def __init__(self, store: PostgresStore) -> None:
        self.store = store

    @asynccontextmanager
    async def write(self) -> AsyncIterator[AsyncSession]:
        async with self.store.space_write() as session:
            yield session

    async def enqueue(
        self,
        tenant: str,
        kind: str,
        *,
        dedup_key: str,
        priority: int = 5,
        max_attempts: int = 3,
        run_at: datetime | None = None,
    ) -> str:
        if kind not in MAINTENANCE:
            raise ValueError("Scan jobs must use authorized scan admission")
        async with self.write() as session:
            return await self.insert_job(session, tenant, kind, dedup_key, priority, max_attempts, run_at)

    @staticmethod
    async def insert_job(
        session: AsyncSession,
        tenant: str,
        kind: str,
        dedup_key: str,
        priority: int,
        max_attempts: int,
        run_at: datetime | None = None,
        *,
        scan_id: str | None = None,
        source_hash: str | None = None,
        **metadata_fields: Any,
    ) -> str:
        job_id = str(UUID(scan_id)) if scan_id else str(uuid4())
        if kind == "scan":
            if not scan_id or not source_hash or len(bytes.fromhex(source_hash)) != 32:
                raise ValueError("Invalid scan reference")
            payload = {"scan_id": job_id, "source_hash": source_hash}
        elif kind in MAINTENANCE:
            payload = {}
        else:
            raise ValueError("Unknown job type")
        now = server_now()
        key = str(uuid5(NAMESPACE_URL, f"jm:brain:{tenant}:{kind}:{dedup_key}"))
        stmt = (
            upsert(session)(jobs)
            .values(
                **metadata_fields,
                id=job_id,
                tenant_id=tenant,
                job_type=kind,
                priority=priority,
                status="pending",
                payload=payload,
                source_hash=source_hash,
                dedup_key=key,
                run_at=run_at or now,
                created_at=now,
                attempts=0,
                max_attempts=max_attempts,
            )
            .on_conflict_do_nothing(index_elements=["dedup_key"])
            .returning(jobs.c.id)
        )
        saved = await session.scalar(stmt)
        return str(saved or (await session.execute(select(jobs.c.id).filter_by(dedup_key=key))).scalar_one())

    async def claim(self, maximum: int, per_tenant: int, *, only_id: str | None = None) -> Job | None:
        async with self.write() as session:
            # Serialize the capacity decision across processes, never the handler.
            if session.get_bind().dialect.name == "postgresql":
                if not await session.scalar(select(func.pg_try_advisory_xact_lock(81192, 48))):
                    return None
            running = jobs.alias("running")
            count = select(func.count()).select_from(running).where(running.c.status == "running")
            if int(await session.scalar(count) or 0) >= maximum:
                return None
            scoped = count.where(running.c.tenant_id == jobs.c.tenant_id).correlate(jobs)
            query = select(jobs.c.id).where(
                jobs.c.status == "pending",
                jobs.c.run_at <= server_now(),
                scoped.scalar_subquery() < per_tenant,
            )
            if only_id is not None:
                query = query.where(jobs.c.id == only_id)
            for adapter, limit in ADAPTER_LIMITS.items():
                query = query.where(
                    or_(
                        jobs.c.adapter.is_(None),
                        jobs.c.adapter != adapter,
                        scoped.where(running.c.adapter == adapter).scalar_subquery() < limit,
                    )
                )
            job_id = await session.scalar(
                query.order_by(jobs.c.priority, jobs.c.run_at, jobs.c.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job_id is None:
                return None
            now = server_now()
            stmt = (
                update(jobs)
                .filter_by(id=job_id, status="pending")
                .values(
                    status="running",
                    lease_token=str(uuid4()),
                    started_at=now,
                    heartbeat_at=now,
                    attempts=jobs.c.attempts + 1,
                )
                .returning(*jobs.c)
            )
            return dict((await session.execute(stmt)).mappings().one())

    @staticmethod
    def owned(job: Job, stale_seconds: float) -> Any:
        return (
            (jobs.c.id == job["id"])
            & (jobs.c.tenant_id == job["tenant_id"])
            & (jobs.c.status == "running")
            & (jobs.c.lease_token == job["lease_token"])
            & (jobs.c.heartbeat_at > server_now() - timedelta(seconds=stale_seconds))
        )

    async def heartbeat(self, job: Job, stale_seconds: float) -> bool:
        async with self.write() as session:
            return bool(
                await session.scalar(
                    update(jobs)
                    .where(self.owned(job, stale_seconds))
                    .values(heartbeat_at=server_now())
                    .returning(jobs.c.id)
                )
            )

    @staticmethod
    async def finish(session: AsyncSession, job: Job, stale_seconds: float) -> bool:
        done = await session.scalar(
            update(jobs)
            .where(BrainQueue.owned(job, stale_seconds))
            .values(status="done", completed_at=server_now(), lease_token=None, error=None)
            .returning(jobs.c.id)
        )
        if done:
            await session.execute(delete(sources).filter_by(id=done))
        return bool(done)

    @staticmethod
    async def failure(session: AsyncSession, job: Job, reason: str, *, terminal: bool) -> None:
        # Caller has locked and checked the current lease. Persist reason codes only.
        now = server_now()
        if terminal or job["attempts"] >= job["max_attempts"]:
            await session.execute(
                update(jobs)
                .filter_by(id=job["id"])
                .values(status="failed", completed_at=now, error=reason, lease_token=None)
            )
            await release(session, job)
            await session.execute(delete(sources).filter_by(id=job["id"]))
            await session.execute(
                update(scans).filter_by(id=job["id"], status="pending").values(status="failed", payload=None)
            )
        else:
            await session.execute(
                update(jobs)
                .filter_by(id=job["id"])
                .values(
                    status="pending",
                    lease_token=None,
                    error=reason,
                    run_at=now + timedelta(seconds=5 ** min(job["attempts"], 4)),
                )
            )

    async def fail(self, job: Job, stale_seconds: float, *, terminal: bool = False,
                   reason: str = "handler_failed") -> None:
        async with self.write() as session:
            current = await session.scalar(
                select(jobs.c.id).where(self.owned(job, stale_seconds)).with_for_update()
            )
            if current:
                await self.failure(session, job, reason, terminal=terminal)

    async def recover(self, stale_seconds: float) -> None:
        async with self.write() as session:
            rows = await session.execute(
                select(jobs)
                .where(
                    jobs.c.status == "running",
                    jobs.c.heartbeat_at <= server_now() - timedelta(seconds=stale_seconds),
                )
                .limit(100)
                .with_for_update(skip_locked=True)
            )
            for row in rows.mappings():
                await self.failure(
                    session, dict(row), "lease_expired", terminal=row["adapter"] in ADAPTER_LIMITS
                )

    @staticmethod
    async def archive(session: AsyncSession, tenant: str) -> None:
        now = server_now()
        keys = [col.name for col in archive.c]
        rows = (
            await session.execute(
                select(jobs)
                .filter_by(tenant_id=tenant)
                .where(jobs.c.status.in_(("done", "failed")), jobs.c.completed_at < now - timedelta(days=7))
                .order_by(jobs.c.completed_at)
                .limit(500)
                .with_for_update(skip_locked=True)
            )
        ).mappings()
        for row in rows:
            await session.execute(insert(archive).values({k: row[k] for k in keys}))
            await session.execute(delete(jobs).filter_by(id=row["id"]))
        await session.execute(
            delete(archive)
            .filter_by(tenant_id=tenant)
            .where(archive.c.completed_at < now - timedelta(days=30))
        )


async def expire_sources(session: AsyncSession, now: datetime) -> None:
    rows = (
        await session.execute(
            select(jobs)
            .where(jobs.c.expires_at <= now, jobs.c.status.in_(("running", "pending")))
            .order_by(jobs.c.id)
            .with_for_update(skip_locked=True)
        )
    ).mappings()
    for row in rows:
        await BrainQueue.failure(session, dict(row), "source_expired", terminal=True)
    await session.execute(delete(sources).where(sources.c.expires_at <= now))
    await session.execute(
        update(jobs)
        .where(jobs.c.expires_at <= now, jobs.c.source_hash.is_not(None))
        .values(
            source_hash=None,
            input_digest=None,
            context_hash=None,
            source_ref=None,
            source_version=None,
            payload={},
        )
    )
    await session.execute(delete(archive).where(archive.c.completed_at < now - timedelta(days=30)))


class InMemoryJobQueue(BrainQueue):
    """Isolated SQLite memory database using the same state transitions as PostgreSQL."""

    def __init__(self) -> None:
        super().__init__(PostgresStore("sqlite+aiosqlite:///:memory:"))
        self.lock = asyncio.Lock()

    async def initialize(self) -> None:
        async with self.store.engine.begin() as connection:
            await connection.run_sync(metadata.create_all)

    @asynccontextmanager
    async def write(self) -> AsyncIterator[AsyncSession]:
        async with self.lock:
            async with super().write() as session:
                yield session
