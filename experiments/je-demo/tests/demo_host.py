"""Loopback integration host. The demo client never controls the production clock."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
import os
import logging
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from threading import Thread
import time
from unittest.mock import patch

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "hosted"))
from jm_hosted.config import Settings
from jm_hosted.main import create_app
from jm_hosted.routers import score
from tests.conftest import headers as hosted_owner_headers

baseline = ContextVar("dispatch_baseline", default=False)


class IssuanceClock(datetime):
    @classmethod
    def now(cls, tz=None):
        instant = super().now(tz)
        return instant - timedelta(days=2) if baseline.get() else instant


@contextmanager
def serve(port: int = 0, *, app_ready: Callable[[FastAPI], None] | None = None):
    """Real JM routes, existing fixture owner, Business fixture plan, historical issuance in EB-06."""
    env = {"ZDR_MASTER_KEY": secrets.token_hex(32), "CURSOR_SIGNING_KEY": secrets.token_hex(32)}
    with patch.dict(os.environ, env), patch.object(logging.getLogger("jm_hosted.telemetry"), "disabled", True), patch.object(score, "datetime", IssuanceClock):
        key = getattr(hosted_owner_headers, "__wrapped__")()["X-API-Key"]
        jm = create_app(in_memory=True, settings=Settings(jm_env="development", database_url="",
                                                          jm_rate_limit_exempt_keys={key},
                                                          entity_features_enabled=True))
        jm.state.fixture_plans = {"tenant-a": "business", "tenant-b": "business"}
        if app_ready is not None:
            app_ready(jm)
        issued: Counter[str] = Counter()

        @jm.middleware("http")
        async def test_calendar(request: Request, call_next):
            sid = request.url.path.split("/")[-2] if request.url.path.endswith("/score") else ""
            dispatch = any(str(space.id) == sid and (space.config.name == "EB-06 Field dispatch" or space.config.name.startswith("DU-34 Dispatch "))
                           for space in jm.state.spaces.values())
            token = baseline.set(dispatch and issued[sid] < 500)
            if dispatch:
                issued[sid] += 1
            try:
                response = await call_next(request)
                if request.url.path.endswith("/health"):
                    response.headers["X-JM-Demo-Calendar"] = "Local test host: first 500 dispatch receipts issued two days earlier"
                return response
            finally:
                baseline.reset(token)

        app = FastAPI()
        dist = REPO / "jm-frontend" / "dist"
        if dist.is_dir():
            app.mount("/docs", StaticFiles(directory=dist / "docs", html=True))
            app.mount("/jm/brain/assets", StaticFiles(directory=dist / "assets"))

            @app.get("/jm/brain/{path:path}")
            def shell(path: str):
                return FileResponse(dist / "index.html")

        app.mount("/du34", StaticFiles(directory=REPO / "experiments" / "je-demo"))
        app.mount("/jm", jm)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
            sock.listen(128)
            server = uvicorn.Server(uvicorn.Config(app, log_level="error", log_config=None, access_log=False))
            thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(1200):
                    if server.started:
                        break
                    if not thread.is_alive():
                        raise RuntimeError("Local JM failed to start")
                    time.sleep(.025)
                if not server.started:
                    raise RuntimeError("Local JM timed out at startup")
                yield f"http://127.0.0.1:{sock.getsockname()[1]}", key
            finally:
                server.should_exit = True
                thread.join(10)


if __name__ == "__main__":
    # Reproduce the local report through the same public runner CLI that targets Railway.
    with serve() as (base, owner):
        runner = Path(__file__).resolve().parents[1] / "scenario_runner.py"
        result = subprocess.run([sys.executable, str(runner), "--base", base, *sys.argv[1:]],
                                env={**os.environ, "JM_API_KEY": owner})
    sys.exit(result.returncode)
