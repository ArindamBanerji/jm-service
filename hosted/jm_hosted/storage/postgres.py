"""Async tenant-scoped repository. Each public write owns one transaction."""
from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import event as sa_event, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from jm_hosted.db.models import (api_keys, billing_accounts, billing_events, decisions, monthly_usage, observations,
                                  public_rate_windows, rate_windows, spaces, tenants, webhook_configs)
from jm_hosted.config import Settings
from jm_hosted.storage.database_url import normalize_database_url
from jm_hosted.storage.erasure import ErasureJournal, async_url, event_bindings
from jm_hosted.storage.purge import erase, lock_billing_intake
from jm_hosted.storage.schema import jm_schema


class PostgresStore:
    def __init__(self, url: str, *, engine: AsyncEngine | None = None,
                 settings: Settings | None = None) -> None:
        normalized_url, ssl_connect_args = normalize_database_url(url)
        database_url = async_url(normalized_url)
        dialect = database_url.get_backend_name()
        schema = (settings.jm_db_schema if dialect == "postgresql" else None) if settings else jm_schema(dialect)
        self.version_table = "jm.jm_alembic_version" if schema else "alembic_version"
        if engine is None:
            pool_options: dict[str, int] = {}
            if database_url.get_backend_name() == "postgresql":
                pool_size = int(os.environ.get("DATABASE_POOL_SIZE", "20"))
                if pool_size < 1:
                    raise ValueError("DATABASE_POOL_SIZE must be positive")
                pool_options = {"pool_size": pool_size, "max_overflow": 5}
            connect_args: dict[str, Any] = {"server_settings": {"search_path": schema}} if schema else {}
            connect_args.update(ssl_connect_args)
            engine = create_async_engine(database_url, hide_parameters=True,
                                         connect_args=connect_args, **pool_options)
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
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        journal_url = settings.jm_purge_journal_url if settings else os.environ.get("JM_PURGE_JOURNAL_URL")
        self.journal = ErasureJournal(journal_url, engine.url) if journal_url else None

    def deletion_journal(self) -> ErasureJournal:
        if self.journal is None:
            raise RuntimeError("Configure an independent JM_PURGE_JOURNAL_URL")
        return self.journal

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
        logging.getLogger(__name__).info("Tenant erasure committed tenant_id=%s replay=%s deleted=%s",
            tenant_id, replay, json.dumps(counts, sort_keys=True),
            extra={"tenant_id": tenant_id, "replay": replay, "deleted_counts": counts})
        if not replay:
            await journal.complete(tenant_id)
        return True

    async def insert_billing_event(self, event_id: str, event: dict[str, Any]) -> bool:
        statement = cast(Any, pg_insert(billing_events) if self.engine.dialect.name == "postgresql"
                         else sqlite_insert(billing_events))
        statement = statement.values(provider_event_id=event_id, payload=event,
            received_at=datetime.now(timezone.utc)).on_conflict_do_nothing(index_elements=["provider_event_id"])
        async with self.sessions.begin() as session:
            if self.journal is not None:
                await lock_billing_intake(session, purge=False)
                if await self.journal.matches(event_bindings(event)):
                    return False
            result = await session.execute(statement)
            return bool(cast(Any, result).rowcount)

    async def create_tenant(self, email: str, zdr: bool) -> str:
        tenant = str(uuid4())
        async with self.sessions.begin() as session:
            await session.execute(insert(tenants).values(id=tenant, email=email, zdr=zdr))
        return tenant

    async def provision_tenant(self, email: str, zdr: bool, owner_key_hash: str) -> str:
        """Create tenant, initial billing period, owner key and audit in one commit."""
        from jm_hosted.safety.audit import append
        tenant_id = str(uuid4())
        key_id = str(uuid4())
        month = datetime.now(timezone.utc).date().replace(day=1)
        async with self.sessions.begin() as session:
            await session.execute(insert(tenants).values(id=tenant_id, email=email, zdr=zdr))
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
        from jm_hosted.safety.audit import append
        now = datetime.now(timezone.utc)
        month = now.date().replace(day=1)
        candidate = str(uuid4())
        statement = cast(Any, pg_insert(tenants) if self.engine.dialect.name == "postgresql"
                         else sqlite_insert(tenants))
        async with self.sessions.begin() as session:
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
                api_keys.c.revoked_at.is_(None)).limit(1))).scalar_one_or_none()
            if active is not None:
                return tenant_id, None, created
            if self.journal is not None and await self.journal.requested(tenant_id):
                return tenant_id, None, created
            key_id = str(uuid4())
            await session.execute(insert(api_keys).values(id=key_id, tenant_id=tenant_id,
                                                          key_hash=owner_key_hash, role="owner"))
            await append(session, tenant_id, "KEY_CREATE", object_id=key_id)
            return tenant_id, key_id, created

    async def public_rate_limit(self, route: str, ip_hash: str, maximum: int, now: datetime) -> bool:
        minute = now.replace(second=0, microsecond=0)
        statement = cast(Any, pg_insert(public_rate_windows) if self.engine.dialect.name == "postgresql"
                         else sqlite_insert(public_rate_windows))
        statement = statement.values(route=route, ip_hash=ip_hash, minute=minute, used=1)
        statement = statement.on_conflict_do_update(
            index_elements=["route", "ip_hash", "minute"],
            set_={"used": public_rate_windows.c.used + 1}).returning(public_rate_windows.c.used)
        async with self.sessions.begin() as session:
            used = (await session.execute(statement)).scalar_one()
        return bool(used <= maximum)

    async def tenant(self, tenant_id: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            return cast(Mapping[str, Any] | None, (await session.execute(select(tenants).where(tenants.c.id == tenant_id))).mappings().first())

    async def create_key(self, tenant_id: str, key_hash: str, role: str) -> str:
        from jm_hosted.safety.audit import append
        key_id = str(uuid4())
        async with self.sessions.begin() as session:
            await session.execute(insert(api_keys).values(id=key_id, tenant_id=tenant_id, key_hash=key_hash, role=role))
            await append(session, tenant_id, "KEY_CREATE", object_id=key_id)
        return key_id

    async def key_by_hash(self, key_hash: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            row = cast(Mapping[str, Any] | None, (await session.execute(select(api_keys).where(api_keys.c.key_hash == key_hash,
                                                                 api_keys.c.revoked_at.is_(None)))).mappings().first())
            if row is not None and self.journal is not None and await self.journal.requested(str(row["tenant_id"])):
                return None
            return row

    async def revoke_key(self, tenant_id: str, key_id: str) -> bool:
        from jm_hosted.safety.audit import append
        async with self.sessions.begin() as session:
            result = await session.execute(update(api_keys).where(api_keys.c.tenant_id == tenant_id,
                                                                  api_keys.c.id == key_id,
                                                                  api_keys.c.revoked_at.is_(None))
                                           .values(revoked_at=datetime.now(timezone.utc)))
            revoked = bool(cast(Any, result).rowcount)
            if revoked:
                await append(session, tenant_id, "KEY_REVOKE", object_id=key_id)
            return revoked

    async def rate_limit(self, key_id: str, maximum: int, now: datetime) -> bool:
        minute = now.replace(second=0, microsecond=0)
        async with self.sessions.begin() as session:
            # Serialize the first insert as well as updates for this key.
            await session.execute(select(api_keys.c.id).where(api_keys.c.id == key_id).with_for_update())
            row = (await session.execute(select(rate_windows).where(rate_windows.c.key_id == key_id,
                                                                     rate_windows.c.minute == minute)
                                         .with_for_update())).mappings().first()
            if row is None:
                await session.execute(insert(rate_windows).values(key_id=key_id, minute=minute, used=1))
                return True
            if row["used"] >= maximum:
                return False
            await session.execute(update(rate_windows).where(rate_windows.c.key_id == key_id,
                                                             rate_windows.c.minute == minute)
                                  .values(used=row["used"] + 1))
            return True

    @asynccontextmanager
    async def space_write(self) -> AsyncIterator[AsyncSession]:
        async with self.sessions.begin() as session:
            # SQLite ignores SELECT FOR UPDATE. Reserve its writer before reading
            # quota, checkpoint or ownership state used by this transaction.
            if self.engine.dialect.name == "sqlite":
                await session.execute(text("BEGIN IMMEDIATE"))
            yield session

    async def check_space_quota(self, session: AsyncSession, tenant_id: str) -> None:
        from jm_hosted.billing.metering import current_plan
        from jm_hosted.billing.tiers import enforce_space_limit
        plan = await current_plan(session, tenant_id, datetime.now(timezone.utc))
        enforce_space_limit(plan, await self.active_space_count(session, tenant_id))

    async def create_space(self, tenant_id: str, values: Mapping[str, Any]) -> None:
        async with self.space_write() as session:
            await session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id).with_for_update())
            await self.check_space_quota(session, tenant_id)
            await session.execute(insert(spaces).values(tenant_id=tenant_id, **values))

    @staticmethod
    async def active_space_count(session: AsyncSession, tenant_id: str) -> int:
        return (await session.execute(select(func.count()).select_from(spaces).where(
            spaces.c.tenant_id == tenant_id, spaces.c.deleted_at.is_(None)))).scalar_one()

    async def delete_space(self, tenant_id: str, space_id: str) -> bool:
        from jm_hosted.safety.audit import append
        async with self.space_write() as session:
            # Verification locks the space before appending to the tenant audit chain.
            row = await session.scalar(select(spaces.c.id).where(spaces.c.tenant_id == tenant_id,
                spaces.c.id == space_id, spaces.c.deleted_at.is_(None)).with_for_update(key_share=True))
            if row is None:
                return False
            await append(session, tenant_id, "SPACE_DELETE", object_id=space_id)
            await session.execute(update(spaces).where(spaces.c.id == space_id)
                                  .values(deleted_at=datetime.now(timezone.utc)))
            await session.execute(update(webhook_configs).where(webhook_configs.c.space_id == space_id)
                                  .values(active=False))
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id,
                billing_accounts.c.writable_space == space_id).values(writable_space=None))
        return True

    async def space(self, tenant_id: str, space_id: str) -> Mapping[str, Any] | None:
        async with self.sessions() as session:
            return cast(Mapping[str, Any] | None, (await session.execute(select(spaces).where(spaces.c.deleted_at.is_(None), spaces.c.tenant_id == tenant_id,
                                                                spaces.c.id == space_id))).mappings().first())

    async def list_spaces(self, tenant_id: str) -> list[Mapping[str, Any]]:
        async with self.sessions() as session:
            return cast(list[Mapping[str, Any]], (await session.execute(select(spaces).where(spaces.c.deleted_at.is_(None), spaces.c.tenant_id == tenant_id)
                                               .order_by(spaces.c.id))).mappings().all())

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
