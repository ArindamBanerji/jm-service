"""Disposable loopback worker for the browser qualification. HTTP responses come from JM."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Any
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
import uvicorn

HOSTED = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOSTED))
from jm_hosted import brain_engine
from jm_hosted.storage.brain_queue import BrainQueue, Job
from jm_hosted.config import Settings
from jm_hosted.main import create_app
from jm_hosted.storage.erasure import schema as journal_schema
from tests.test_brain_engine import build_pilot


def serve(directory: Path) -> None:
    database = "sqlite:///" + (directory / "main.db").as_posix()
    journal = "sqlite:///" + (directory / "journal.db").as_posix()
    os.environ.update(
        DATABASE_URL=database,
        JM_PURGE_JOURNAL_URL=journal,
        JM_ENV="development",
        KEY_PEPPER=secrets.token_hex(32),
        ZDR_MASTER_KEY=secrets.token_hex(32),
        CURSOR_SIGNING_KEY=secrets.token_hex(32),
        OPERATOR_TOKEN="test-operator",
    )
    config = Config(str(HOSTED / "alembic.ini"))
    config.set_main_option("script_location", str(HOSTED / "migrations"))
    command.upgrade(config, "head")
    db = create_engine(journal)
    try:
        journal_schema.create_all(db)
    finally:
        db.dispose()
    settings = Settings(
        brain_engine_enabled=True, jm_db_schema="jm", entity_features_enabled=True
    )
    with TestClient(create_app(settings=settings)) as bootstrap:
        pilot = build_pilot(bootstrap, database)
    jm = create_app(settings=settings)
    extracting: dict[str, asyncio.Event] = {}
    observed: dict[str, asyncio.Event] = {}
    execute = brain_engine.execute_scan

    async def hold_computation(
        app: FastAPI, queue: BrainQueue, job: Job, stale_seconds: float
    ) -> None:
        scan_id = str(job["id"])
        extracting.setdefault(scan_id, asyncio.Event()).set()
        await asyncio.wait_for(
            observed.setdefault(scan_id, asyncio.Event()).wait(), timeout=60
        )
        await execute(app, queue, job, stale_seconds)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with jm.router.lifespan_context(jm):
            yield

    app = FastAPI(lifespan=lifespan)
    app.mount("/jm", jm)
    app.mount("/du34", StaticFiles(directory=HOSTED.parent / "experiments/je-demo"))

    @app.middleware("http")
    async def observe_status(request: Request, call_next: Any) -> Response:
        if not request.url.path.endswith("/status"):
            return await call_next(request)  # type: ignore[no-any-return]
        # Hold the real claim until the first poll has read the running state.
        scan_id = request.url.path.split("/")[-2]
        await asyncio.wait_for(
            extracting.setdefault(scan_id, asyncio.Event()).wait(), timeout=30
        )
        response: Response = await call_next(request)
        observed.setdefault(scan_id, asyncio.Event()).set()
        return response

    with socket.socket() as sock, patch.object(
        brain_engine, "execute_scan", hold_computation
    ):
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="error", access_log=False)
        )

        def stop_on_eof() -> None:
            sys.stdin.readline()
            server.should_exit = True

        Thread(target=stop_on_eof, daemon=True).start()
        print(
            json.dumps(
                dict(
                    origin=f"http://127.0.0.1:{sock.getsockname()[1]}",
                    sid=pilot.d.sid,
                    key=pilot.d.headers["Authorization"].removeprefix("Bearer "),
                    source=pilot.body(),
                )
            ),
            flush=True,
        )
        server.run(sockets=[sock])


if __name__ == "__main__":
    with TemporaryDirectory(prefix="jm-r9-browser-") as root:
        serve(Path(root))
