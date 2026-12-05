"""Replay consent withdrawals from a journal kept outside recoverable project backups."""
from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import inspect, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from db.content_retention import prediction_snapshot_metadata, purge_expired_content, span_metadata
from db.models import Domain, LabelContent, LabelLog, Prediction


logger = logging.getLogger(__name__)
_CREATE_JOURNAL_TABLE = ("CREATE TABLE IF NOT EXISTS withdrawals "
                         "(project_id TEXT PRIMARY KEY, withdrawn_at TEXT NOT NULL)")


def journal_path(legacy_db: str) -> Path:
    configured = os.environ.get("DLJ_WITHDRAWAL_JOURNAL")
    if configured:
        return Path(configured).resolve()
    if any(os.getenv(k, "").strip().lower() == "production" for k in
           ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT", "ENVIRONMENT")):
        raise RuntimeError("Configure the independently retained DLJ_WITHDRAWAL_JOURNAL")
    return Path(legacy_db).resolve().with_suffix(".withdrawals.sqlite")


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(_CREATE_JOURNAL_TABLE)


def _open(path: Path) -> sqlite3.Connection:
    missing = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path.as_uri() + "?mode=rwc", uri=True, timeout=10)
    try:
        conn.execute(_CREATE_JOURNAL_TABLE)
        conn.commit()
        if missing:
            logger.warning("First boot: created missing consent withdrawal journal")
        return conn
    except BaseException:
        conn.close()
        raise


def record(path: Path, project_id: UUID, at: datetime) -> None:
    with closing(_open(path)) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO withdrawals VALUES (?, ?)",
                     (str(project_id), at.isoformat()))


def _entries(path: Path) -> dict[UUID, datetime]:
    with closing(_open(path)) as conn:
        return {UUID(project): datetime.fromisoformat(at)
                for project, at in conn.execute("SELECT project_id, withdrawn_at FROM withdrawals")}


async def scrub(session: AsyncSession, project: Domain, at: datetime) -> int:
    if project.content_withdrawn_at is None:
        project.settings_version += 1
    project.content_withdrawn_at = project.content_withdrawn_at or at
    project.content_consent = False
    project.content_consent_at = None
    await session.flush()
    purged = await purge_expired_content(session, project.id)
    scope = (LabelLog.tenant_id == project.tenant_id, LabelLog.domain_id == project.domain_id)
    await session.execute(update(LabelLog).where(*scope).values(text=None, notes=None, review_notes=None))
    contents = await session.scalars(select(LabelContent).join(
        LabelLog, LabelContent.label_log_id == LabelLog.id).where(*scope))
    for content in contents:
        content.spans_json = span_metadata(content.spans_json)
        if content.image_url and content.image_url.lower().startswith("data:"):
            content.image_url = None
    predictions = await session.stream_scalars(select(Prediction).where(
        Prediction.project_id == project.id).execution_options(yield_per=16))
    async for batch in predictions.partitions():
        for prediction in batch:
            clean = prediction_snapshot_metadata(prediction, keep_media_ref=True)
            if prediction.original_content != clean:
                prediction.original_content = clean
        await session.flush()
    return purged.get(str(project.id), 0)


async def reconcile(engine: AsyncEngine, path: Path) -> None:
    entries = await asyncio.to_thread(_entries, path)
    async with async_sessionmaker(engine, expire_on_commit=False).begin() as session:
        connection = await session.connection()
        if not await connection.run_sync(lambda c: inspect(c).has_table("domains")):
            if entries or os.environ.get("DLJ_WITHDRAWAL_JOURNAL"):
                raise RuntimeError("Migrate the project database before replaying withdrawals")
            return
        projects = await session.scalars(select(Domain).where(or_(
            Domain.content_withdrawn_at.is_not(None), Domain.id.in_(entries.keys())
        )).order_by(Domain.id).with_for_update())
        for project in projects:
            at = entries.get(project.id) or project.content_withdrawn_at
            assert at is not None
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            if project.id not in entries:
                await asyncio.to_thread(record, path, project.id, at)
            await scrub(session, project, at)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Provision the withdrawal journal before first deployment")
    parser.add_argument("path", type=Path)
    initialize(parser.parse_args().path)
