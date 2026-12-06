"""Persistent erasure requests and provider identifiers in a separate database."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Column, DateTime, Insert, MetaData, String, Table, inspect, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.storage.database_url import normalize_database_url

logger = logging.getLogger(__name__)

schema = MetaData()
requests = Table("jm_erasure_requests", schema,
    Column("tenant_id", String(36), primary_key=True),
    Column("requested_at", DateTime(timezone=True), nullable=False),
    Column("live_completed_at", DateTime(timezone=True)))
bindings = Table("jm_erasure_bindings", schema,
    Column("tenant_id", String(36), primary_key=True),
    Column("digest", String(64), primary_key=True, index=True))


def async_url(url: str) -> URL:
    parsed = make_url(url)
    backend = parsed.get_backend_name()
    return parsed.set(drivername={"postgresql": "postgresql+asyncpg", "sqlite": "sqlite+aiosqlite"}[backend])


def binding(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}/{value}".encode()).hexdigest()


def event_bindings(event: dict[str, Any]) -> set[str]:
    """Prefer explicit tenant scope, otherwise use typed provider identifiers."""
    data = event.get("data")
    if not isinstance(data, dict):
        return set()
    custom = data.get("custom_data")
    if isinstance(custom, dict) and isinstance(custom.get("tenant_id"), str):
        return {binding("tenant", custom["tenant_id"].lower())}
    keys = {binding(kind, value) for kind in ("customer", "subscription", "transaction")
            if isinstance(value := data.get(kind + "_id"), str) and value}
    family = str(event.get("event_type", "")).partition(".")[0]
    if family in {"customer", "subscription", "transaction"} and isinstance(data.get("id"), str):
        keys.add(binding(family, data["id"]))
    if isinstance(custom, dict) and isinstance(custom.get("batch_id"), str):
        keys.add(binding("batch", custom["batch_id"]))
    items = data.get("items")
    if family == "transaction" and isinstance(items, list):
        for item in items:
            price = item.get("price") if isinstance(item, dict) else None
            if isinstance(price, dict):
                batch = price.get("custom_data")
                if isinstance(batch, dict) and isinstance(batch.get("batch_id"), str):
                    keys.add(binding("batch", batch["batch_id"]))
                description = price.get("description")
                if isinstance(description, str) and description.startswith("JM usage batch "):
                    keys.add(binding("batch", description.removeprefix("JM usage batch ")))
    return keys


def validate_journal_url(journal: URL, product: URL | None) -> None:
    if journal.get_backend_name() == "sqlite" and journal.database in (None, "", ":memory:"):
        raise ValueError("Use a durable erasure database")
    if product is not None and journal.get_backend_name() == product.get_backend_name():
        if journal.get_backend_name() == "sqlite":
            if Path(journal.database or "").resolve() == Path(product.database or "").resolve():
                raise ValueError("Use a separate durable erasure database")
        elif journal.database == product.database and journal.host == product.host and (journal.port or 5432) == (product.port or 5432):
            raise ValueError("Use a separate durable erasure database")


class ErasureJournal:
    def __init__(self, url: str, product: URL) -> None:
        normalized_url, connect_args = normalize_database_url(url)
        journal = async_url(normalized_url)
        validate_journal_url(journal, product)
        self.engine = create_async_engine(journal, hide_parameters=True,
                                          connect_args=connect_args)

    def _insert_new(self, table: Table) -> Insert:
        if self.engine.dialect.name == "postgresql":
            return pg_insert(table).on_conflict_do_nothing()
        return sqlite_insert(table).on_conflict_do_nothing()

    async def initialize(self) -> None:
        first_boot = False
        if self.engine.dialect.name == "sqlite":
            # SQLAlchemy accepts sqlite:/// URLs directly; only its parsed
            # database path belongs in filesystem operations.
            database = self.engine.url.database
            assert database is not None
            path = Path(database).resolve()
            first_boot = not path.exists() or path.stat().st_size == 0
            path.parent.mkdir(parents=True, exist_ok=True)
        async with self.engine.begin() as conn:
            if await conn.run_sync(lambda sync: inspect(sync).has_table("tenants")):
                raise ValueError("Journal database contains product tables")
            if self.engine.dialect.name == "sqlite":
                existing = set(await conn.run_sync(lambda sync: inspect(sync).get_table_names()))
                expected = set(schema.tables)
                if existing and existing != expected:
                    raise ValueError("Erasure journal schema is invalid")
            await conn.run_sync(schema.create_all)
        if first_boot:
            logger.warning("First boot: created missing JM erasure journal")

    async def request(self, tenant_id: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(self._insert_new(requests).values(
                tenant_id=tenant_id, requested_at=datetime.now(timezone.utc)))
            await conn.execute(self._insert_new(bindings).values(
                tenant_id=tenant_id, digest=binding("tenant", tenant_id)))

    async def requested(self, tenant_id: str) -> bool:
        async with self.engine.connect() as conn:
            return (await conn.scalar(select(requests.c.tenant_id).where(requests.c.tenant_id == tenant_id))) is not None

    async def matches(self, digests: set[str]) -> bool:
        async with self.engine.connect() as conn:
            return (await conn.scalar(select(bindings.c.digest).where(bindings.c.digest.in_(digests)).limit(1))) is not None

    async def remember(self, tenant_id: str, digests: set[str]) -> set[str]:
        async with self.engine.begin() as conn:
            if digests:
                await conn.execute(self._insert_new(bindings),
                                   [{"tenant_id": tenant_id, "digest": item} for item in digests])
            return set(await conn.scalars(select(bindings.c.digest).where(bindings.c.tenant_id == tenant_id)))

    async def queued(self, *, replay: bool) -> list[str]:
        query = select(requests.c.tenant_id).order_by(requests.c.requested_at, requests.c.tenant_id)
        if not replay:
            query = query.where(requests.c.live_completed_at.is_(None))
        async with self.engine.connect() as conn:
            return list(await conn.scalars(query))

    async def complete(self, tenant_id: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(update(requests).where(requests.c.tenant_id == tenant_id,
                requests.c.live_completed_at.is_(None)).values(live_completed_at=datetime.now(timezone.utc)))
