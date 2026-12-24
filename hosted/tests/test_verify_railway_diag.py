"""Production-mode verify over loopback HTTP, through combined_app and asyncpg."""
from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.storage.database_url import normalize_database_url
from scripts.probe_rl_pipeline import database


@pytest.fixture
def live_space(tmp_path: Path, recovery_postgres_url: str, api_environment: None,
               monkeypatch: pytest.MonkeyPatch, sample_space_config: dict) -> Iterator[tuple[httpx.Client, str, str]]:
    hosted = Path(__file__).resolve().parents[1]
    with database(tmp_path, postgres=True) as url:
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setenv("JM_DB_SCHEMA", "jm")
        monkeypatch.setenv("JM_ENV", "production")
        command.upgrade(Config(str(hosted / "alembic.ini")), "head")
        env = dict(os.environ, JM_DB_PATH=str(tmp_path / "tenants.db"), JM_VERIFY_DEBUG="true",
                   DLJ_JOURNAL_CHECKPOINT_DIR=str(tmp_path / "checkpoints"),
                   PYTHONPATH=os.pathsep.join((str(hosted.parent), str(hosted))))
        # Let the OS allocate the listening port. Wait for Uvicorn's post-startup message.
        log = tmp_path / "server.log"
        with log.open("wb") as output:
            server = subprocess.Popen([sys.executable, "-m", "uvicorn", "combined_app:app",
                                       "--host", "127.0.0.1", "--port", "0", "--no-access-log"],
                                      env=env, cwd=tmp_path, stdout=output, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 35
                while True:
                    logs = log.read_text(errors="replace")
                    address = re.search(r"Uvicorn running on (http://127\.0\.0\.1:\d+)", logs)
                    if address:
                        break
                    if server.poll() is not None or time.monotonic() >= deadline:
                        pytest.fail("Uvicorn failed to start: " + logs[-3000:])
                    time.sleep(.05)
                with httpx.Client(base_url=address[1] + "/jm/", trust_env=False, timeout=10) as client:
                    account = client.post("register", json={"email": f"{uuid4()}@example.test"})
                    account.raise_for_status()
                    owner = account.json()
                    # The timestamp sweep issues more than ten requests in one minute.
                    client.post("v1/admin/set-tier", headers={"Authorization": "Bearer " + env["OPERATOR_TOKEN"]},
                                json={"tenant_id": owner["tenant_id"], "plan": "starter"}).raise_for_status()
                    client.headers["Authorization"] = "Bearer " + owner["api_key"]
                    space = client.post("v1/spaces", json=sample_space_config)
                    space.raise_for_status()
                    yield client, "v1/spaces/" + space.json()["id"], url
            finally:
                server.terminate()
                server.wait(timeout=10)


async def _read_scored_at(url: str, receipt_id: str) -> datetime:
    async_url, options = normalize_database_url(url)
    engine = create_async_engine(async_url, connect_args=options)
    try:
        async with engine.connect() as conn:
            stamp = await conn.scalar(text("SELECT scored_at FROM jm.decisions WHERE receipt_id=:rid"),
                                      {"rid": receipt_id})
            assert isinstance(stamp, datetime)
            return stamp
    finally:
        await engine.dispose()


def _score(live: tuple[httpx.Client, str, str], sample: dict) -> tuple[dict[str, str], datetime]:
    client, path, url = live
    response = client.post(path + "/score", headers={"Idempotency-Key": str(uuid4())}, json=sample)
    assert response.status_code == 201, response.text
    score = response.json()
    body = {"receipt_id": score["receipt_id"], "executed_action": score["action"], "evidence_id": str(uuid4())}
    return body, asyncio.run(_read_scored_at(url, body["receipt_id"]))


def test_verify_timestamp_formats(live_space: tuple[httpx.Client, str, str], sample_score_input: dict) -> None:
    client, path, _ = live_space
    body, stamp = _score(live_space, sample_score_input)
    utc = stamp.astimezone(timezone.utc)
    for wire_time in (utc.isoformat().replace("+00:00", "Z"), utc.isoformat(),
                      utc.astimezone(timezone(timedelta(hours=-8))).isoformat()):
        response = client.post(path + "/verify", json={**body, "observed_at": wire_time})
        assert response.status_code == 200, (wire_time, response.text)
        assert response.json()["verdict"] == "CONFIRM"


def test_verify_observed_at_range(live_space: tuple[httpx.Client, str, str], sample_score_input: dict,
                                  tmp_path: Path) -> None:
    client, path, _ = live_space
    for offset in (timedelta(seconds=1), timedelta(seconds=60), timedelta(milliseconds=1),
                   timedelta(milliseconds=-600), timedelta(seconds=-6)):
        body, stamp = _score(live_space, sample_score_input)
        observed = stamp + offset
        valid = timedelta(seconds=-5) <= offset <= timedelta(seconds=60)
        response = client.post(path + "/verify", json={**body, "observed_at": observed.isoformat()})
        assert response.status_code == (200 if valid else 422), (offset, response.text)
        if not valid:
            assert response.json()["detail"] == "Observation time is invalid"
        assert "[VD] receipt=" not in (tmp_path / "server.log").read_text(errors="replace")


def test_scored_at_timezone_aware(live_space: tuple[httpx.Client, str, str], sample_score_input: dict) -> None:
    _, stamp = _score(live_space, sample_score_input)
    assert stamp.tzinfo is not None and stamp.utcoffset() == timedelta(0)
