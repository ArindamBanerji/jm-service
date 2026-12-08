"""Real single-worker service on an isolated PostgreSQL schema for release journeys and latency."""
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import uvicorn
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import async_sessionmaker

import billing
import jm_service
import scheduler
from db import connection
from scripts.dlj_latency_bench import measure
from tests.harness.fixtures.factory import Factory
from tests.harness.fixtures.pg_schema import database


async def serve(directory: Path) -> None:
    sqlite = "--full-cycle" in sys.argv and os.getenv("DLJ_DATABASE_URL", "").startswith("sqlite")
    async with database(directory, sqlite, pooled=True) as engine:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        connection.AsyncSessionLocal = billing.AsyncSessionLocal = scheduler.AsyncSessionLocal = sessions
        jm_service.labeling_engine = engine
        jm_service.DB_PATH = str(directory / "legacy.db")
        from db.withdrawal import initialize, journal_path
        initialize(journal_path(jm_service.DB_PATH))
        os.environ["WEBHOOK_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
        key = await Factory(sessions).user()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(jm_service.app, log_level="error"))
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Release fixture startup failed")
                    await asyncio.sleep(.02)
                if "--measure" in sys.argv:
                    await measure(url, key)
                elif "--full-cycle" in sys.argv:
                    from tests.test_full_cycle_load import run_full_cycle

                    admin = secrets.token_urlsafe(32)
                    os.environ["ADMIN_API_KEY"] = admin
                    await asyncio.to_thread(run_full_cycle, url, admin)
                elif "--playwright" in sys.argv:
                    env = {**os.environ, "DLJ_PORT": str(listener.getsockname()[1])}
                    command = [
                        "node", "node_modules/@playwright/test/cli.js", "test", "--reporter=list",
                        *sys.argv[sys.argv.index("--playwright") + 1:]]
                    await asyncio.to_thread(lambda: subprocess.run(command, env=env, check=True))
                else:
                    print(json.dumps({"url": url, "key": key}), flush=True)
                    await asyncio.to_thread(sys.stdin.readline)
            finally:
                server.should_exit = True
                await task


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    with tempfile.TemporaryDirectory() as root:
        asyncio.run(serve(Path(root)))
