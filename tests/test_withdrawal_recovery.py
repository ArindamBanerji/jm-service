"""Read the same historical project through export and restored service startup."""
from contextlib import asynccontextmanager, closing
from datetime import datetime, timedelta, timezone
import inspect
import json
from pathlib import Path
import sqlite3
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
import scheduler
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from db.models import Domain, LabelContent, LabelLog, RetainedText
from db.withdrawal import initialize, reconcile, record
from tests.harness.conftest import anyio_backend, wire
from tests.harness.fixtures.factory import Factory
from tests.harness.fixtures.pg_schema import database
from tests.test_content_consent import batch, project_id

pytestmark = pytest.mark.anyio
wire_context = asynccontextmanager(inspect.unwrap(wire))


async def test_missing_withdrawal_journal_requires_provisioning(tmp_path: Path, monkeypatch) -> None:
    journal = tmp_path / "fresh" / "withdrawals.sqlite"
    monkeypatch.setenv("DLJ_WITHDRAWAL_JOURNAL", str(journal))
    async with database(tmp_path, True) as engine:
        with pytest.raises(sqlite3.OperationalError):
            await reconcile(engine, journal)
        assert not journal.exists()
        initialize(journal)
        await reconcile(engine, journal)
    with closing(sqlite3.connect(journal)) as db:
        assert db.execute("SELECT count(*) FROM withdrawals").fetchone() == (0,)
    project = UUID("00000000-0000-0000-0000-000000000001")
    at = datetime.now(timezone.utc)
    record(journal, project, at)
    with closing(sqlite3.connect(journal)) as db:
        assert db.execute("SELECT project_id FROM withdrawals").fetchall() == [(str(project),)]


async def test_restore_replays_withdrawal_before_first_read(tmp_path: Path, monkeypatch) -> None:
    journal = tmp_path / "independent-journal.sqlite"
    initialize(journal)
    monkeypatch.setenv("DLJ_WITHDRAWAL_JOURNAL", str(journal))
    restored = tmp_path / "restored"
    restored.mkdir()
    async with database(tmp_path, True) as engine:
        factory = Factory(async_sessionmaker(engine, expire_on_commit=False))
        async with wire_context(factory, engine, tmp_path, monkeypatch) as w:
            await factory.domain()
            project = await project_id(w)
            key = w.client.headers["X-Api-Key"]
            await w.request("PATCH", f"/v1/projects/{project}/consent", json={"content_consent": True})
            await w.request("POST", "/v1/projects/demo/upload?include_text=true", json=batch("recover"))
            url = "/v1/projects/demo/labels/recover"
            assert (await w.request("GET", url)).json()["text"]
            with closing(sqlite3.connect(tmp_path / "modern.db")) as live:
                with closing(sqlite3.connect(restored / "modern.db")) as backup:
                    live.backup(backup)
            await w.request("DELETE", f"/v1/projects/{project}/consent")
    async with database(restored, True, initialize=False) as engine:
        factory = Factory(async_sessionmaker(engine, expire_on_commit=False))
        monkeypatch.setattr(factory, "user", AsyncMock(return_value=key))
        async with wire_context(factory, engine, restored, monkeypatch) as w:
            assert (await w.request("GET", url)).json()["text"] is None
            assert (await w.request("GET", f"/v1/projects/{project}/consent")).json()["content_withdrawn_at"]
            async with factory.sessions() as session:
                assert await session.scalar(select(RetainedText)) is None
                assert await session.scalar(select(LabelLog.label_id)) == "recover"


async def test_legacy_free_text_excluded_from_csv_and_jsonl(tmp_path: Path, monkeypatch) -> None:
    async with database(tmp_path, True) as engine:
        factory = Factory(async_sessionmaker(engine, expire_on_commit=False))
        async with wire_context(factory, engine, tmp_path, monkeypatch) as w:
            await factory.domain()
            project = await project_id(w)
            await factory.label("legacy")
            async with factory.sessions.begin() as session:
                row = (await session.scalars(select(LabelLog))).one()
                row.notes = row.review_notes = "LEGACY_MARKER"
                session.add(LabelContent(label_log_id=row.id, content_type="text_ner",
                    spans_json=[{"start": 0, "end": 3, "label": "A", "text": "LEGACY_MARKER"},
                                "LEGACY_MARKER"], tags_json=[]))
            for fmt in ("csv", "jsonl"):
                response = await w.request("GET", f"/v1/projects/{project}/export?format={fmt}")
                assert "LEGACY_MARKER" not in response.text
                if fmt == "jsonl":
                    exported = json.loads(response.text)
                    assert exported["content"]["spans"] == [{"start": 0, "end": 3, "label": "A"}]
                    assert exported["notes"] is None and exported["review_notes"] is None


async def test_reconcile_backfills_old_withdrawal_flag(tmp_path: Path, monkeypatch) -> None:
    journal = tmp_path / "withdrawals.sqlite"
    initialize(journal)
    monkeypatch.setenv("DLJ_WITHDRAWAL_JOURNAL", str(journal))
    async with database(tmp_path, True) as engine:
        factory = Factory(async_sessionmaker(engine, expire_on_commit=False))
        async with wire_context(factory, engine, tmp_path, monkeypatch) as w:
            await factory.domain()
            project_id_value = UUID(await project_id(w))
            await w.request("PATCH", f"/v1/projects/{project_id_value}/consent", json={"content_consent": True})
            await w.request("POST", "/v1/projects/demo/upload?include_text=true", json=batch("flagged"))
            async with factory.sessions.begin() as session:
                project = await session.get(Domain, project_id_value)
                assert project is not None
                project.content_withdrawn_at = datetime.now(timezone.utc)
            await reconcile(engine, journal)
            async with factory.sessions() as session:
                assert await session.scalar(select(RetainedText)) is None
            with closing(sqlite3.connect(journal)) as db:
                assert db.execute("SELECT project_id FROM withdrawals").fetchall() == [(str(project_id_value),)]


async def test_hourly_maintenance_physically_removes_expired_text(tmp_path: Path, monkeypatch) -> None:
    async with database(tmp_path, True) as engine:
        factory = Factory(async_sessionmaker(engine, expire_on_commit=False))
        async with wire_context(factory, engine, tmp_path, monkeypatch) as w:
            await factory.domain()
            project = await project_id(w)
            await w.request("PATCH", f"/v1/projects/{project}/consent", json={"content_consent": True})
            await w.request("POST", "/v1/projects/demo/upload?include_text=true", json=batch("ttl"))
            async with factory.sessions.begin() as session:
                retained = (await session.scalars(select(RetainedText))).one()
                retained.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            for name in ("expire_trial_keys", "send_trial_expiry_emails", "cleanup_cancelled_tenants"):
                monkeypatch.setattr(scheduler, name, AsyncMock(return_value=0))
            await scheduler.run_scheduled_tasks()
            async with factory.sessions() as session:
                assert await session.scalar(select(RetainedText)) is None
                assert await session.scalar(select(LabelLog.label_id)) == "ttl"
