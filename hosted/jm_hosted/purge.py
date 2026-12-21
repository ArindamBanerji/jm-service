"""Operator commands for JM erasure and offline restore replay."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import secrets
import sqlite3
from pathlib import Path
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator, Sequence
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from jm_hosted.config import Settings
from jm_hosted.db.models import journal_admission, tenants
from jm_hosted.storage.database_url import normalize_database_url
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.storage.entity_erasure import erase_db


async def run_queue(store: PostgresStore, *, replay: bool) -> int:
    failures = 0
    journal = store.deletion_journal()
    if replay:
        # Verify both sides even on the first startup with an empty queue.
        async with store.sessions() as session:
            await session.execute(select(tenants.c.id).limit(0))
        await journal.matches(set())
    seen = 0
    after = None
    while page := await journal.page(replay=replay, after=after):
        for _, tenant_id in page:
            seen += 1
            try:
                await store.run_purge(tenant_id, replay=replay)
            except Exception as exc:
                print(f"Erasure failed for {tenant_id} ({type(exc).__name__})", file=sys.stderr)
                failures += 1
        after = page[-1]
    entity_after = None
    while entity_page := await journal.entity_page(replay=replay, after=entity_after):
        for _, tenant_id, space_id, entity_id in entity_page:
            try:
                await erase_db(store, tenant_id, UUID(entity_id), replay=replay)
            except Exception as exc:
                print(f"Entity erasure failed for {entity_id} ({type(exc).__name__})", file=sys.stderr)
                failures += 1
        entity_after = entity_page[-1]
    print(f"Processed {seen - failures} erasure requests, {failures} failed")
    return int(bool(failures))


async def admit_journal(store: PostgresStore, *, provision: bool) -> str:
    async with store.space_write() as session:
        probe = None
        if store.engine.dialect.name == "postgresql":
            await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('jm/journal/admission', 0))"))
            probe = secrets.randbits(63)
            await session.execute(text("SELECT pg_advisory_xact_lock(:probe)"), {"probe": probe})
        pinned = await session.scalar(select(journal_admission.c.identity).where(journal_admission.c.id == 1))
        local_bootstrap = (pinned is None and store.engine.dialect.name == "sqlite"
                           and os.environ.get("JM_ENV", "development") == "development"
                           and await session.scalar(select(tenants.c.id).limit(1)) is None)
        actual = await store.deletion_journal().initialize(
            provision=pinned is None and (provision or local_bootstrap), probe=probe)
        if (pinned and pinned != actual) or os.environ.get("JM_ERASURE_JOURNAL_ID", actual) != actual:
            raise ValueError("Erasure journal identity mismatch")
        if pinned is None:
            if not (provision or local_bootstrap or os.environ.get("JM_ERASURE_JOURNAL_ID") == actual):
                raise ValueError("Enroll the existing journal before replay")
            await session.execute(journal_admission.insert().values(id=1, identity=actual))
        return actual


@asynccontextmanager
async def replay_lock(store: PostgresStore) -> AsyncIterator[None]:
    if store.engine.dialect.name == "sqlite":
        path = Path(str(store.engine.url.database)).resolve()
        lock = sqlite3.connect(str(path) + ".replay-lock", timeout=60, check_same_thread=False)
        try:
            await asyncio.to_thread(lock.execute, "BEGIN EXCLUSIVE")
            yield
        finally:
            lock.close()
    else:
        # A dedicated connection avoids consuming a slot needed by the purge transaction.
        url, args = normalize_database_url(os.environ["DATABASE_URL"])
        engine = create_async_engine(url, connect_args=args, poolclass=NullPool)
        try:
            async with engine.begin() as connection:
                await connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('jm/restore/replay', 0))"))
                yield
        finally:
            await engine.dispose()


async def execute(command: str, tenant_id: UUID | None) -> int:
    store = PostgresStore(os.environ["DATABASE_URL"])
    try:
        store.deletion_journal()
        identity = await admit_journal(store, provision=command == "init-journal")
        if command == "init-journal":
            print(f"Enrolled erasure journal {identity}")
        elif command == "replay":
            async with replay_lock(store):
                return await run_queue(store, replay=True)
        elif tenant_id is not None:
            await store.purge_tenant(str(tenant_id))
        else:
            return await run_queue(store, replay=command == "replay")
        return 0
    finally:
        await store.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-journal", help="initialize the independent journal once")
    request = commands.add_parser("request", help="record an authorized request and erase immediately")
    request.add_argument("tenant_id", type=UUID)
    commands.add_parser("run-due", help="retry every outstanding live purge")
    commands.add_parser("replay", help="apply all requests to an isolated restored database")
    commands.add_parser("start-api", help="replay before starting the hosted API")
    commands.add_parser("start-worker", help="replay before starting the hosted worker")
    args = parser.parse_args(argv)
    if args.command in {"start-api", "start-worker"}:
        if args.command == "start-api":
            Settings().validate_startup()
        status = asyncio.run(execute("replay", None))
        if status:
            return status
        if args.command == "start-api":
            from jm_hosted.selftest import startup_check
            status = startup_check()
            if status:
                return status
        service = (["uvicorn", "jm_hosted.main:app", "--no-access-log", "--host", "0.0.0.0",
                    "--port", os.getenv("PORT", "8000")]
                   if args.command == "start-api" else ["jm_hosted.worker"])
        os.execv(sys.executable, [sys.executable, "-m", *service])
    return asyncio.run(execute(args.command, getattr(args, "tenant_id", None)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
