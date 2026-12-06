"""Operator commands for JM erasure and offline restore replay."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from jm_hosted.config import Settings
from jm_hosted.db.models import tenants
from jm_hosted.storage.postgres import PostgresStore


async def run_queue(store: PostgresStore, *, replay: bool) -> int:
    failures = 0
    journal = store.deletion_journal()
    if replay:
        # Verify both sides even on the first startup with an empty queue.
        async with store.sessions() as session:
            await session.execute(select(tenants.c.id).limit(0))
        await journal.matches(set())
    queued = await journal.queued(replay=replay)
    for tenant_id in queued:
        try:
            await store.run_purge(tenant_id, replay=replay)
        except Exception as exc:
            print(f"Erasure failed for {tenant_id} ({type(exc).__name__})", file=sys.stderr)
            failures += 1
    print(f"Processed {len(queued) - failures} erasure requests, {failures} failed")
    return int(bool(failures))


async def execute(command: str, tenant_id: UUID | None) -> int:
    store = PostgresStore(os.environ["DATABASE_URL"])
    try:
        journal = store.deletion_journal()
        await journal.initialize()
        if command == "init-journal":
            pass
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
        service = (["uvicorn", "jm_hosted.main:app", "--no-access-log", "--host", "0.0.0.0",
                    "--port", os.getenv("PORT", "8000")]
                   if args.command == "start-api" else ["jm_hosted.worker"])
        os.execv(sys.executable, [sys.executable, "-m", *service])
    return asyncio.run(execute(args.command, getattr(args, "tenant_id", None)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
