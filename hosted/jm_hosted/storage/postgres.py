"""Async tenant-scoped repository. Each public write owns one transaction."""
from __future__ import annotations

import json
import logging
import os
from math import ceil
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import event as sa_event, func, insert, select, text, update
from sqlalchemy.pool import QueuePool
from jm_hosted.score_trace import enabled, trace
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from jm_hosted.db.models import (api_keys, billing_accounts, billing_events, event_binding_index, decisions, monthly_usage, observations,
                                  public_rate_windows, rate_windows, spaces, tenants, webhook_configs)
from jm_hosted.config import Settings
from jm_hosted.storage.database_url import normalize_database_url, pool_options
from jm_hosted.storage.erasure import ErasureJournal, async_url, event_bindings
from jm_hosted.storage.purge import erase, lock_billing_intake, lock_lifecycle
from jm_hosted.storage.schema import jm_schema
from jm_hosted.conservation.schema import policy as conservation_policy


class RotationExpired(LookupError):
    """The presented key has completed its rotation grace period."""


class InactiveKey(LookupError):
    """The key was revoked or erased after principal lookup."""


def _trace_pool(engine: AsyncEngine, step: str) -> None:
    if enabled():
        pool = engine.pool
        if isinstance(pool, QueuePool):
            trace(f"POOL step={step} size={pool.size()} checkedout={pool.checkedout()} overflow={pool.overflow()}")
        else:
            trace(f"POOL step={step} type={type(pool).__name__}")


class _SessionFactory(async_sessionmaker[AsyncSession]):
    def __call__(self, **local_kw: Any) -> AsyncSession:
        session = super().__call__(**local_kw)
        if isinstance(session.bind, AsyncEngine):
            _trace_pool(session.bind, "sessions")
        return session


class PostgresStore:
    def __init__(self, url: str, *, engine: AsyncEngine | None = None,
                 settings: Settings | None = None, role: str = "api") -> None:
        normalized_url, ssl_connect_args = normalize_database_url(url)
        database_url = async_url(normalized_url)
        dialect = database_url.get_backend_name()
        schema = (settings.jm_db_schema if dialect == "postgresql" else None) if settings else jm_schema(dialect)
        self.version_table = "jm.jm_alembic_version" if schema else "alembic_version"
        if engine is None:
            limits = pool_options(role) if dialect == "postgresql" else {}
            connect_args: dict[str, Any] = {"server_settings": {"search_path": schema}} if schema else {}
            if dialect == "postgresql" and role == "api":
                connect_args.setdefault("server_settings", {})["lock_timeout"] = "5s"
            connect_args.update(ssl_connect_args)
            engine = create_async_engine(database_url, hide_parameters=True, pool_pre_ping=dialect == "postgresql",
                                         connect_args=connect_args, **limits)
            if engine.dialect.name == "sqlite":
                @sa_event.listens_for(engine.sync_engine, "connect")
                def enable_fks(connection: Any, _: Any) -> None:
                    cursor = connection.cursor()
                    try:
                        cursor.execute("PRAGMA foreign_keys = ON")
                    finally:
                        cursor.close()
        elif schema:
            # A supplied engine may already have a pool; set the path on each checkout.
            @sa_event.listens_for(engine.sync_engine, "checkout")
            def select_schema(connection: Any, _: Any, __: Any) -> None:
                cursor = connection.cursor()
                try:
                    cursor.execute("SET search_path TO jm")
                finally:
                    cursor.close()
        self.engine = engine
        self.sessions: async_sessionmaker[AsyncSession] = _SessionFactory(
            engine, expire_on_commit=False, info={"brain_engine_enabled": (settings or Settings()).brain_engine_enabled}
        )
        journal_url = settings.jm_purge_journal_url if settings else os.environ.get("JM_PURGE_JOURNAL_URL")
        self.journal = ErasureJournal(journal_url, engine.url) if journal_url else None

    def deletion_journal(self) -> ErasureJournal:
        if self.journal is None:
            raise RuntimeError("Configure an independent JM_PURGE_JOURNAL_URL")
        return self.journal

    async def entity_barrier_active(self, space_id: str, entity_id: str | None = None) -> bool:
        """Authoritative scoped fence check for API and worker admission."""
        from jm_hosted.storage.entity_erasure import barrier, ensure_barrier_table
        async with self.sessions() as session:
            await ensure_barrier_table(session)
            return await barrier(session, space_id, entity_id)

    async def erase_entity(self, tenant_id: str, entity_id: str, *, replay: bool = False) -> dict[str, int]:
        from jm_hosted.storage.entity_erasure import erase_db
        return await erase_db(self, tenant_id, UUID(entity_id), replay=replay)

    async def close(self) -> None:
        await self.engine.dispose()
        if self.journal is not None:
            await self.journal.engine.dispose()

    async def suspend(self, tenant_id: str) -> None:
        async with self.sessions.begin() as session:
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                                  .values(account_status="past_due"))

    async def delete(self, tenant_id: str) -> None:
        await self.purge_tenant(tenant_id)

    async def purge_tenant(self, tenant_id: str) -> None:
        """Persist an authorized erasure request and apply it to the live tenant."""
        tenant_id = str(UUID(tenant_id))
        await self.deletion_journal().request(tenant_id)
        await self.run_purge(tenant_id)

    async def run_purge(self, tenant_id: str, *, replay: bool = False) -> bool:
        tenant_id = str(UUID(tenant_id))
        journal = self.deletion_journal()
        if not await journal.requested(tenant_id):
            return False
        async with self.sessions.begin() as session:
            counts = await erase(session, journal, tenant_id)
        logging.getLogger(__name__).info("Tenant erasure committed replay=%s deleted=%s",
            replay, json.dumps(counts, sort_keys=True),
            extra={"replay": replay, "deleted_counts": counts})
        if not replay:
            await journal.complete(tenant_id)
        return True

    async def insert_billing_event(self, event_id: str, event: dict[str, Any]) -> bool:
        statement = cast(Any, pg_insert(billing_events) if self.engine.dialect.name == "postgresql"
                         else sqlite_insert(billing_events))
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        statement = statement.values(provider_event_id=event_id, payload=event,
            received_at=now, next_attempt_at=now).on_conflict_do_nothing(index_elements=["provider_event_id"])
        async with self.sessions.begin() as session:
            if self.journal is not None:
                await lock_billing_intake(session, purge=False)
                if await self.journal.matches(event_bindings(event)):
                    return False
            inserted = await session.scalar(statement.returning(billing_events.c.provider_event_id))
            if inserted is None:
                return False
            bindings = [{"event_id": event_id, "digest": key} for key in event_bindings(event)]
            if bindings:
                await session.execute(insert(event_binding_index), bindings)
            return True

    async def create_tenant(self, email: str, zdr: bool) -> str:
        tenant = str(uuid4())
        async with self.sessions.begin() as session:
            await session.execute(insert(tenants).values(id=tenant, email=email.strip().lower(), zdr=zdr))
        return tenant

    async def provision_tenant(self, email: str, zdr: bool, owner_key_hash: str) -> str:
        """Create tenant, initial billing period, owner key and audit in one commit."""
        from jm_hosted.safety.audit import append
        tenant_id = str(uuid4())
        key_id = str(uuid4())
        month = datetime.now(timezone.utc).date().replace(day=1)  # TIMING-SAFE: server-owned UTC timestamp
        async with self.sessions.begin() as session:
            await session.execute(insert(tenants).values(id=tenant_id, email=email.strip().lower(), zdr=zdr))
            await session.execute(insert(billing_accounts).values(tenant_id=tenant_id))
            await session.execute(insert(monthly_usage).values(tenant_id=tenant_id, month=month,
                                                                plan="free", scored=0, verified=0,
                                                                unit_usd=0))
            await session.execute(insert(api_keys).values(id=key_id, tenant_id=tenant_id,
                                                          key_hash=owner_key_hash, role="owner"))
            await append(session, tenant_id, "KEY_CREATE", object_id=key_id)
        return tenant_id

    async def register_free(self, email: str, owner_key_hash: str) -> tuple[str, str | None, bool]:
        """Create one Free account or issue a key after a failed first delivery."""
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        month = now.date().replace(day=1)
        email = email.strip().lower()
        candidate = str(uuid4())
        statement = cast(Any, pg_insert(tenants) if self.engine.dialect.name == "postgresql"
                         else sqlite_insert(tenants))
        async with self.space_write() as session:
            existing = (await session.execute(select(tenants.c.id).where(
                func.lower(tenants.c.email) == email).with_for_update())).scalar_one_or_none()
            created = False
            if existing is None:
                inserted = (await session.execute(statement.values(id=candidate, email=email, zdr=False)
                    .on_conflict_do_nothing(index_elements=["email"])
                    .returning(tenants.c.id))).scalar_one_or_none()
                created = inserted is not None
                existing = inserted or (await session.execute(select(tenants.c.id).where(
                    func.lower(tenants.c.email) == email).with_for_update())).scalar_one()
            tenant_id = str(existing)
            if created:
                await session.execute(insert(billing_accounts).values(tenant_id=tenant_id))
                await session.execute(insert(monthly_usage).values(tenant_id=tenant_id, month=month,
                    plan="free", scored=0, verified=0, unit_usd=0))
            active = (await session.execute(select(api_keys.c.id).where(
                api_keys.c.tenant_id == tenant_id, api_keys.c.role == "owner",
                api_keys.c.rotation_parent_id.is_(None), api_keys.c.revoked_at.is_(None)).limit(1))).scalar_one_or_none()
            if active is not None:
                return tenant_id, None, created
            if self.journal is not None and await self.journal.requested(tenant_id):
                return tenant_id, None, created
            key_id = str(uuid4())
            await session.execute(insert(api_keys).values(id=key_id, tenant_id=tenant_id,
                                                          key_hash=owner_key_hash, role="owner", revoked_at=now))
            await session.execute(update(tenants).where(tenants.c.id == tenant_id)
                                  .values(pending_registration_key=key_id))
            return tenant_id, key_id, created

    async def activate_registration(self, tenant_id: str, key_id: str) -> bool:
        """Activate the most recently reserved key once, after the mailbox send succeeds."""
        from jm_hosted.safety.audit import append
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=15)  # TIMING-SAFE: server-owned UTC timestamp
        async with self.space_write(tenant_id) as session:
            reservation = await session.scalar(update(tenants).where(tenants.c.id == tenant_id,
                tenants.c.pending_registration_key == key_id).values(pending_registration_key=None)
                .returning(tenants.c.id))
            if reservation is None or await session.scalar(select(api_keys.c.id).where(
                    api_keys.c.tenant_id == tenant_id, api_keys.c.role == "owner",
                    api_keys.c.rotation_parent_id.is_(None), api_keys.c.revoked_at.is_(None)).limit(1)):
                return False
            activated = await session.scalar(update(api_keys).where(api_keys.c.id == key_id,
                api_keys.c.tenant_id == tenant_id, api_keys.c.revoked_at >= cutoff)
                .values(revoked_at=None).returning(api_keys.c.id))
            if activated is None:
                return False
            await append(session, tenant_id, "KEY_CREATE", object_id=key_id)
            return True

    async def registration_retry_after(self, ip_hash: str, now: datetime) -> int:
        """Count five attempts in a rolling hour across processes, including invalid requests."""
        return await self.rolling_retry_after("/register", ip_hash, 5, timedelta(hours=1), now)

    async def rolling_retry_after(self, route: str, bucket: str, maximum: int,
                                 window: timedelta, now: datetime) -> int:
        cutoff = now - window
        async with self.space_write() as session:
            if self.engine.dialect.name == "postgresql":
                await session.execute(select(func.pg_advisory_xact_lock(
                    func.hashtextextended("jm" + route + "/" + bucket, 0))))
            c = public_rate_windows.c
            rows = (await session.execute(select(c.minute, c.used).where(
                c.route == route, c.ip_hash == bucket, c.minute > cutoff
            ).order_by(c.minute).limit(maximum))).all()
            if sum(row.used for row in rows) >= maximum:
                oldest = rows[0].minute
                if oldest.tzinfo is None:
                    oldest = oldest.replace(tzinfo=timezone.utc)
                return int(max(1, ceil((oldest - cutoff).total_seconds())))
            statement: Any = (pg_insert(public_rate_windows) if self.engine.dialect.name == "postgresql"
                              else sqlite_insert(public_rate_windows))
            await session.execute(statement.values(route=route, ip_hash=bucket, minute=now, used=1)
                                  .on_conflict_do_update(index_elements=["route", "ip_hash", "minute"],
                                                         set_={"used": c.used + 1}))
            return 0

    async def public_rate_limit(self, route: str, ip_hash: str, maximum: int, now: datetime) -> bool:
        minute = now.replace(second=0, microsecond=0)
        statement = cast(Any, pg_insert(public_rate_windows) if self.engine.dialect.name == "postgresql"
                         else sqlite_insert(public_rate_windows))
        statement = statement.values(route=route, ip_hash=ip_hash, minute=minute, used=1)
        statement = statement.on_conflict_do_update(
            index_elements=["route", "ip_hash", "minute"],
            set_={"used": public_rate_windows.c.used + 1},
            where=public_rate_windows.c.used < maximum).returning(public_rate_windows.c.used)
        async with self.sessions.begin() as session:
            used = (await session.execute(statement)).scalar_one_or_none()
        return used is not None

    async def tenant(self, tenant_id: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            return cast(Mapping[str, Any] | None, (await session.execute(select(tenants).where(tenants.c.id == tenant_id))).mappings().first())

    async def create_key(self, tenant_id: str, key_hash: str, role: str) -> str:
        from jm_hosted.safety.audit import append
        key_id = str(uuid4())
        async with self.space_write() as session:
            await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())
            await session.execute(insert(api_keys).values(id=key_id, tenant_id=tenant_id, key_hash=key_hash, role=role))
            await append(session, tenant_id, "KEY_CREATE", object_id=key_id)
        return key_id

    async def key_by_hash(self, key_hash: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            row = cast(Mapping[str, Any] | None, (await session.execute(select(api_keys).where(api_keys.c.key_hash == key_hash,
                                                                 api_keys.c.revoked_at.is_(None)))).mappings().first())
            if row is not None and (expiry := row.get("rotation_expires_at")) is not None:
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                if expiry <= datetime.now(timezone.utc):
                    raise RotationExpired
                # Preserve key-scoped grants and honor recovery or revocation of the current key.
                parent = (await session.execute(select(api_keys).where(
                    api_keys.c.id == row["rotation_parent_id"], api_keys.c.tenant_id == row["tenant_id"],
                    api_keys.c.revoked_at.is_(None), api_keys.c.rotation_parent_id.is_(None)
                ))).mappings().first()
                row = dict(parent) if parent is not None else None
        if row is not None and self.journal is not None and await self.journal.requested(str(row["tenant_id"])):
            return None
        return row

    async def revoke_key(self, tenant_id: str, key_id: str) -> bool:
        from jm_hosted.safety.audit import append
        async with self.space_write() as session:
            await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())
            result = await session.execute(update(api_keys).where(api_keys.c.tenant_id == tenant_id,
                                                                  api_keys.c.id == key_id,
                                                                  api_keys.c.revoked_at.is_(None))
                                           .values(revoked_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
            revoked = bool(cast(Any, result).rowcount)
            if revoked:
                await append(session, tenant_id, "KEY_REVOKE", object_id=key_id)
            return revoked

    async def rate_limit(self, key_id: str, maximum: int, now: datetime) -> bool:
        minute = now.replace(second=0, microsecond=0)
        async with self.space_write() as session:
            # Take the tenant lock before the key lock, as recovery and revocation do.
            # KEY SHARE permits other admissions while fencing physical erasure.
            tenant_id = await session.scalar(select(tenants.c.id).join(api_keys).where(
                api_keys.c.id == key_id).with_for_update(read=True, key_share=True, of=tenants))
            if tenant_id is None or not await session.scalar(select(api_keys.c.id).where(
                    api_keys.c.id == key_id, api_keys.c.revoked_at.is_(None)).with_for_update(read=True)):
                raise InactiveKey
            statement: Any = (pg_insert(rate_windows) if self.engine.dialect.name == "postgresql"
                              else sqlite_insert(rate_windows))
            admitted = await session.scalar(statement.values(tenant_id=tenant_id, minute=minute, used=1)
                .on_conflict_do_update(index_elements=["tenant_id", "minute"],
                    set_={"used": rate_windows.c.used + 1}, where=rate_windows.c.used < maximum)
                .returning(rate_windows.c.used))
            return admitted is not None

    @staticmethod
    async def reserve_sqlite_writer(session: AsyncSession) -> None:
        # A diagnostic session joins an already reserved outer transaction.
        if not isinstance(session.bind, AsyncConnection) or not session.bind.in_transaction():
            await session.execute(text("BEGIN IMMEDIATE"))

    @asynccontextmanager
    async def space_write(self, tenant_id: str | None = None, *, exclusive: bool = False) -> AsyncIterator[AsyncSession]:
        _trace_pool(self.engine, "space_write")
        # Keep the transaction lifecycle explicit.  A score may commit its
        # read phase before CPU-bound scorer initialization and start a fresh
        # transaction for the write tail; ``async_sessionmaker.begin`` treats
        # that legitimate hand-off as a closed context-manager error.
        async with self.sessions() as session:
            # SQLite ignores SELECT FOR UPDATE. Reserve its writer before reading
            # quota, checkpoint or ownership state used by this transaction.
            if self.engine.dialect.name == "sqlite":
                await self.reserve_sqlite_writer(session)
            else:
                await session.begin()
                if tenant_id is not None:
                    await lock_lifecycle(session, tenant_id, erasing=exclusive)
            try:
                yield session
            except BaseException:
                await session.rollback()
                raise
            else:
                await session.commit()

    async def check_space_quota(self, session: AsyncSession, tenant_id: str) -> None:
        from jm_hosted.billing.metering import current_plan
        from jm_hosted.billing.tiers import enforce_space_limit
        plan = await current_plan(session, tenant_id, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        enforce_space_limit(plan, await self.active_space_count(session, tenant_id), tenant_id)

    async def create_space(self, tenant_id: str, values: Mapping[str, Any]) -> None:
        from jm_hosted import policy
        from jm_hosted.models import PolicyDates
        config = dict(values["config"])
        fields = {key: values.get(key, config.get(key)) for key in PolicyDates.model_fields}
        dates = PolicyDates.model_validate(fields)
        async with self.space_write(tenant_id) as session:
            await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())
            await policy.check_db(session, tenant_id, UUID(str(values["id"])), dates)
            await self.check_space_quota(session, tenant_id)
            record = dict(values) | dates.model_dump() | {"config": {k: v for k, v in config.items() if k not in fields}}
            await session.execute(insert(spaces).values(tenant_id=tenant_id, **record))

    @staticmethod
    async def active_space_count(session: AsyncSession, tenant_id: str) -> int:
        return (await session.execute(select(func.count()).select_from(spaces).where(
            spaces.c.tenant_id == tenant_id, spaces.c.deleted_at.is_(None)))).scalar_one()

    async def delete_space(self, tenant_id: str, space_id: str) -> bool:
        from jm_hosted.safety.audit import append
        from jm_hosted.db.models import decision_chains, eval_agents
        from sqlalchemy import delete, or_
        async with self.space_write(tenant_id, exclusive=True) as session:
            # Verification locks the space before appending to the tenant audit chain.
            row = await session.scalar(select(spaces.c.id).where(spaces.c.tenant_id == tenant_id,
                spaces.c.id == space_id, spaces.c.deleted_at.is_(None)).with_for_update(key_share=True))
            if row is None:
                return False
            await append(session, tenant_id, "SPACE_DELETE", object_id=space_id)
            from jm_hosted.storage.brain_queue import discard_scans
            await discard_scans(session, tenant_id, space_id)
            from jm_hosted.db.models import expertise_scans, expertise_capacity, expertise_replays, expertise_hints, expertise_dependencies, expertise_reviews
            from jm_hosted.db.models import extractor_credentials, extractor_registrations
            for table in (extractor_credentials, extractor_registrations, expertise_reviews, expertise_replays, expertise_dependencies, expertise_hints, expertise_scans):
                await session.execute(delete(table).where(table.c.tenant_id == tenant_id, table.c.space_id == space_id))
            # Retain anonymous daily spend until the UTC retention sweep.
            await session.execute(delete(expertise_capacity).filter_by(tenant_id=tenant_id, space_id=space_id)
                                  .where(expertise_capacity.c.bucket != "external-total"))
            await session.execute(delete(decision_chains).where(decision_chains.c.tenant_id == tenant_id,
                or_(decision_chains.c.source_space_id == space_id, decision_chains.c.target_space_id == space_id)))
            await session.execute(update(spaces).where(spaces.c.id == space_id)
                                  .values(deleted_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
            await session.execute(update(eval_agents).filter_by(tenant_id=tenant_id, space_id=space_id, is_active=True)
                                  .values(is_active=False, updated_at=func.now()))
            await session.execute(update(webhook_configs).where(webhook_configs.c.space_id == space_id)
                                  .values(active=False))
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id,
                billing_accounts.c.writable_space == space_id).values(writable_space=None))
            from jm_hosted.conservation import budget
            await budget.refresh_space(session, tenant_id, space_id)
            await session.execute(update(conservation_policy).where(conservation_policy.c.tenant_id == tenant_id)
                .values(seq=conservation_policy.c.seq + 1))
        return True

    async def space(self, tenant_id: str, space_id: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            return cast(Mapping[str, Any] | None, (await session.execute(select(spaces).where(spaces.c.deleted_at.is_(None), spaces.c.tenant_id == tenant_id,
                                                                spaces.c.id == space_id))).mappings().first())

    async def list_spaces(self, tenant_id: str, *, limit: int = 101,
                          after: UUID | None = None, as_of: date | None = None) -> list[Mapping[str, Any]]:
        query = select(spaces.c.id, spaces.c.config, spaces.c.revision, spaces.c.evidence_policy,
                       spaces.c.created_at, spaces.c.effective_from, spaces.c.effective_until).where(
            spaces.c.tenant_id == tenant_id, spaces.c.deleted_at.is_(None))
        if as_of is not None:
            from jm_hosted.policy import date_filter
            query = query.where(date_filter(as_of))
        if after is not None:
            query = query.where(spaces.c.id > str(after))
        async with self.sessions() as session:
            rows = (await session.execute(query.order_by(spaces.c.id).limit(limit))).mappings()
            return [dict(row) for row in rows]

    async def save_decision(self, tenant_id: str, values: Mapping[str, Any]) -> None:
        async with self.sessions.begin() as session:
            await session.execute(insert(decisions).values(tenant_id=tenant_id, **values))

    async def decision(self, tenant_id: str, receipt_id: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            return cast(Mapping[str, Any] | None, (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant_id,
                                                                   decisions.c.receipt_id == receipt_id))).mappings().first())

    async def save_observation(self, tenant_id: str, receipt_id: str, values: Mapping[str, Any]) -> None:
        async with self.sessions.begin() as session:
            parent = (await session.execute(select(decisions.c.receipt_id).where(
                decisions.c.tenant_id == tenant_id, decisions.c.receipt_id == receipt_id))).scalar_one_or_none()
            if parent is None:
                raise LookupError("Receipt not found")
            await session.execute(insert(observations).values(receipt_id=receipt_id, **values))

    async def observation(self, tenant_id: str, receipt_id: str, evidence_id: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            return cast(Mapping[str, Any] | None, (await session.execute(select(observations).join(decisions)
                    .where(decisions.c.tenant_id == tenant_id, observations.c.receipt_id == receipt_id,
                           observations.c.evidence_id == evidence_id))).mappings().first())

    async def usage(self, tenant_id: str, month: date) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            return cast(Mapping[str, Any] | None, (await session.execute(select(monthly_usage).where(monthly_usage.c.tenant_id == tenant_id,
                                                                       monthly_usage.c.month == month))).mappings().first())
