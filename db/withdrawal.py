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

from sqlalchemy import func, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from db import journal_checkpoint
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


def initialize(path: Path, *, trusted_sha256: str | None = None) -> None:
    journal_checkpoint.provision(path, "withdrawals", _CREATE_JOURNAL_TABLE, trusted_sha256)


def _open(path: Path) -> sqlite3.Connection:
    return journal_checkpoint.open_verified(path, "withdrawals")


def record(path: Path, project_id: UUID, at: datetime) -> None:
    with closing(_open(path)) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO withdrawals VALUES (?, ?)",
                     (str(project_id), at.isoformat()))
        journal_checkpoint.advance(conn, "withdrawals")


PAGE_SIZE = 64
SCRUB_VERSION = 1


def _page(path: Path, after: str) -> list[tuple[str, str]]:
    with closing(_open(path)) as conn:
        return conn.execute("SELECT project_id, withdrawn_at FROM withdrawals WHERE project_id > ? "
                            "ORDER BY project_id LIMIT ?", (after, PAGE_SIZE)).fetchall()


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
    after: UUID | None = None
    while True:
        page = select(LabelContent.label_log_id, LabelContent.spans_json).join(
            LabelLog, LabelContent.label_log_id == LabelLog.id).where(*scope)
        if after is not None:
            page = page.where(LabelContent.label_log_id > after)
        rows = (await session.execute(page.order_by(LabelContent.label_log_id).limit(PAGE_SIZE))).all()
        if not rows:
            break
        ids = [row.label_log_id for row in rows]
        await session.execute(update(LabelContent).where(
            LabelContent.label_log_id.in_(ids), func.lower(func.substr(LabelContent.image_url, 1, 5)) == "data:"
        ).values(image_url=None))
        for label_id, spans in rows:
            clean_spans = span_metadata(spans)
            if spans != clean_spans:
                await session.execute(update(LabelContent).where(
                    LabelContent.label_log_id == label_id).values(spans_json=clean_spans))
        after = ids[-1]
        await session.flush()
    predictions = await session.stream_scalars(select(Prediction).where(
        Prediction.project_id == project.id).execution_options(yield_per=16))
    async for batch in predictions.partitions():
        for prediction in batch:
            clean = prediction_snapshot_metadata(prediction, keep_media_ref=True)
            if prediction.original_content != clean:
                prediction.original_content = clean
        await session.flush()
    project.withdrawal_scrub_version = SCRUB_VERSION
    return purged.get(str(project.id), 0)


async def reconcile(engine: AsyncEngine, path: Path) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    after = ""
    page = await asyncio.to_thread(_page, path, after)
    async with engine.connect() as conn:
        if not await conn.run_sync(lambda c: inspect(c).has_table("domains")):
            if page or os.environ.get("DLJ_WITHDRAWAL_JOURNAL"):
                raise RuntimeError("Migrate the project database before replaying withdrawals")
            return
    while page:
        for project_id, stamp in page:
            async with sessions.begin() as session:
                project = await session.scalar(select(Domain).where(
                    Domain.id == UUID(project_id), Domain.withdrawal_scrub_version < SCRUB_VERSION
                ).with_for_update())
                if project is not None:
                    await scrub(session, project, datetime.fromisoformat(stamp))
        after = page[-1][0]
        page = await asyncio.to_thread(_page, path, after)
    # Enroll historical product-side withdrawal flags left by earlier releases.
    cursor: UUID | None = None
    while True:
        async with sessions() as session:
            pending = select(Domain.id).where(Domain.content_withdrawn_at.is_not(None),
                                              Domain.withdrawal_scrub_version < SCRUB_VERSION)
            if cursor is not None:
                pending = pending.where(Domain.id > cursor)
            ids = (await session.scalars(pending.order_by(Domain.id).limit(PAGE_SIZE))).all()
        if not ids:
            return
        for pid in ids:
            async with sessions.begin() as session:
                project = await session.get(Domain, pid, with_for_update=True)
                if project is None or project.withdrawal_scrub_version >= SCRUB_VERSION:
                    continue
                at = project.content_withdrawn_at
                if at is None:
                    continue
                if at.tzinfo is None:
                    at = at.replace(tzinfo=timezone.utc)
                await asyncio.to_thread(record, path, pid, at)
                await scrub(session, project, at)
        cursor = ids[-1]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Provision the withdrawal journal before first deployment")
    parser.add_argument("path", type=Path)
    parser.add_argument("--trusted-sha256")
    args = parser.parse_args()
    initialize(args.path.resolve(), trusted_sha256=args.trusted_sha256)
