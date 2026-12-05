"""DLJ tenant product erasure and offline replay of authorized written requests."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from db import connection
from db.models import (
    Annotator, AnnotatorAlias, AnnotatorAliasRegistry, ApiKey, ConnectorConfigRow,
    Base, Domain, Engine, LabelContent, LabelLog,
    Prediction, ProjectExportSlot, ProjectInvite, ProjectMember, ProjectRequest,
    RetainedText, WebhookAttempt, WebhookDelivery, WebhookEndpoint, WebhookEvent,
)
from db.tenant_lock import lock_tenant


logger = logging.getLogger(__name__)


async def erase_project_data(session: AsyncSession, tenant_id: str) -> None:
    """Caller owns the transaction, tenant guard and key locks."""
    projects = select(Domain.id).where(Domain.tenant_id == tenant_id)
    domains = select(Domain.domain_id).where(Domain.tenant_id == tenant_id)
    await session.execute(projects.order_by(Domain.id).with_for_update())
    endpoints = select(WebhookEndpoint.id).where(WebhookEndpoint.project_id.in_(projects))
    await session.execute(endpoints.order_by(WebhookEndpoint.id).with_for_update())
    deliveries = select(WebhookDelivery.id).where(WebhookDelivery.endpoint_id.in_(endpoints))
    await session.execute(delete(WebhookAttempt).where(WebhookAttempt.delivery_id.in_(deliveries)))
    await session.execute(delete(WebhookDelivery).where(WebhookDelivery.endpoint_id.in_(endpoints)))
    for model, project_column in (
        (ProjectRequest, ProjectRequest.project_id), (WebhookEvent, WebhookEvent.project_id),
        (WebhookEndpoint, WebhookEndpoint.project_id), (ProjectExportSlot, ProjectExportSlot.project_id),
        (Prediction, Prediction.project_id),
    ):
        await session.execute(delete(model).where(project_column.in_(projects)))
    members = select(ProjectMember.id).where(ProjectMember.member_tenant_id == tenant_id)
    await session.execute(delete(ProjectInvite).where(or_(
        ProjectInvite.project_id.in_(projects), ProjectInvite.accepted_member_id.in_(members))))
    await session.execute(delete(ProjectMember).where(or_(
        ProjectMember.project_id.in_(projects), ProjectMember.member_tenant_id == tenant_id)))
    labels = select(LabelLog.id).where(LabelLog.domain_id.in_(domains))
    await session.execute(delete(LabelContent).where(LabelContent.label_log_id.in_(labels)))
    await session.execute(delete(RetainedText).where(RetainedText.label_log_id.in_(labels)))
    for model, domain_column in ((LabelLog, LabelLog.domain_id), (Engine, Engine.domain_id),
                                 (Annotator, Annotator.domain_id)):
        await session.execute(delete(model).where(domain_column.in_(domains)))
    await session.execute(delete(ConnectorConfigRow).where(ConnectorConfigRow.tenant_id == tenant_id))
    await session.execute(delete(AnnotatorAlias).where(AnnotatorAlias.tenant_id == tenant_id))
    await session.execute(delete(AnnotatorAliasRegistry).where(AnnotatorAliasRegistry.tenant_id == tenant_id))
    await session.execute(delete(Domain).where(Domain.tenant_id == tenant_id))


def _journal_path() -> Path:
    path = Path(os.environ.get("DLJ_TENANT_ERASURE_JOURNAL", ""))
    if not path.is_absolute():
        raise ValueError("Set DLJ_TENANT_ERASURE_JOURNAL to the absolute external journal path")
    return path.resolve()


def initialize_journal() -> None:
    path = _journal_path()
    product = connection.engine.url
    if product.get_backend_name() == "sqlite" and product.database and Path(product.database).resolve() == path:
        raise ValueError("Provision the journal outside the product database")
    # Refuse to initialize over an existing journal or product database.
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(_CREATE_JOURNAL_TABLE)


_CREATE_JOURNAL_TABLE = """CREATE TABLE IF NOT EXISTS tenant_erasures (
    case_ref TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, received_at TEXT NOT NULL
)"""


def _open_journal() -> sqlite3.Connection:
    path = _journal_path()
    missing = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path.as_uri() + "?mode=rwc", uri=True)
    try:
        tables = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and "tenant_erasures" not in tables:
            raise sqlite3.OperationalError("External erasure journal schema is invalid")
        db.execute(_CREATE_JOURNAL_TABLE)
        db.commit()
        if missing:
            logger.warning("First boot: created missing tenant erasure journal")
        return db
    except BaseException:
        db.close()
        raise


async def _ensure_first_boot_journal(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Provision a missing journal before replay, warning when product rows exist."""
    path = _journal_path()
    if path.exists():
        with closing(_open_journal()) as db:
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        if "tenant_erasures" in tables:
            return
        if tables:
            raise sqlite3.OperationalError("External erasure journal schema is invalid")
    async with sessions() as session:
        for table in Base.metadata.tables.values():
            if (await session.execute(select(table.c[0]).limit(1))).first() is not None:
                logger.warning("First boot: creating erasure journal alongside existing product data")
                break
    # A newly attached empty volume may contain a zero-byte or empty SQLite
    # file. Only this first-boot path may create the table automatically.
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rwc", uri=True)) as db, db:
        tables = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if tables - {"tenant_erasures"}:
            raise sqlite3.OperationalError("External erasure journal schema is invalid")
        db.execute(_CREATE_JOURNAL_TABLE)


def _record(tenant_id: str, case_ref: str, received_at: datetime) -> datetime:
    stamp = received_at.astimezone(timezone.utc).isoformat()
    with closing(_open_journal()) as db, db:
        db.execute("INSERT INTO tenant_erasures VALUES (?, ?, ?) ON CONFLICT(case_ref) DO NOTHING",
                   (case_ref, tenant_id, stamp))
        if db.execute("SELECT tenant_id, received_at FROM tenant_erasures WHERE case_ref = ?",
                      (case_ref,)).fetchone() != (tenant_id, stamp):
            raise ValueError("Case reference already identifies a different request")
        earliest, = db.execute("SELECT min(received_at) FROM tenant_erasures WHERE tenant_id = ?",
                               (tenant_id,)).fetchone()
    return datetime.fromisoformat(earliest) + timedelta(days=30)


def tenant_journal_required() -> bool:
    return "DLJ_TENANT_ERASURE_JOURNAL" in os.environ or any(
        os.getenv(name, "").strip().lower() == "production" for name in
        ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT", "ENVIRONMENT"))


async def record_terminal_cancellation(tenant_id: str, case_ref: str, terminated_at: datetime) -> None:
    """Record the scheduler's final decision while it still holds the tenant lock."""
    if tenant_journal_required():
        await asyncio.to_thread(_record, tenant_id, "billing:" + case_ref, terminated_at)


async def _erase(session: AsyncSession, tenant_id: str, keys: list[ApiKey]) -> None:
    for key in keys:
        if key.is_active or key.subscription_state != "cleaned_up":
            key.state_version += 1
        key.is_active = False
        key.subscription_state = "cleaned_up"
        key.recovery_token_hash = None
        key.recovery_token_expires = None
    if not keys:
        # A restore may predate key issuance. Reserve the identity so issuance
        # observes the same terminal state as it would on the current database.
        session.add(ApiKey(tenant_id=tenant_id, tenant_name="Erased tenant",
                           key_hash=secrets.token_hex(32), is_active=False,
                           subscription_state="cleaned_up"))
    await erase_project_data(session, tenant_id)


async def _locked_keys(session: AsyncSession, tenant_id: str) -> list[ApiKey]:
    await lock_tenant(session, tenant_id)
    return list(await session.scalars(select(ApiKey).where(
        ApiKey.tenant_id == tenant_id).order_by(ApiKey.id).with_for_update()))


async def request_erasure(tenant_id: str, case_ref: str, received_at: datetime) -> datetime:
    """Offline operator entry point. Commit the external intent before live erasure."""
    if not tenant_id.strip() or len(tenant_id) > 200 or tenant_id == "__legacy_import__":
        raise ValueError("Invalid tenant ID")
    if not case_ref.strip() or len(case_ref) > 200:
        raise ValueError("An opaque authorization case reference is required")
    if received_at.utcoffset() is None or received_at > datetime.now(timezone.utc):
        raise ValueError("Request receipt time must have a UTC offset and cannot be in the future")
    async with connection.AsyncSessionLocal.begin() as session:
        keys = await _locked_keys(session, tenant_id)
        if not keys and await session.scalar(select(Domain.id).where(
                Domain.tenant_id == tenant_id).limit(1)) is None:
            raise ValueError("Unknown DLJ tenant")
        deadline = await asyncio.to_thread(_record, tenant_id, "request:" + case_ref, received_at)
        await _erase(session, tenant_id, keys)
    return deadline


async def replay_tenant_erasures(engine: AsyncEngine | None = None) -> int:
    """After migration, before admitting traffic or starting any worker."""
    sessions = connection.AsyncSessionLocal if engine is None else async_sessionmaker(engine)
    await _ensure_first_boot_journal(sessions)
    with closing(_open_journal()) as db:
        tenants = db.execute("SELECT DISTINCT tenant_id FROM tenant_erasures ORDER BY tenant_id").fetchall()
    for (tenant_id,) in tenants:
        async with sessions.begin() as session:
            keys = await _locked_keys(session, tenant_id)
            await _erase(session, tenant_id, keys)
    return len(tenants)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-journal", help="Provision a new external journal once")
    request = commands.add_parser("request", help="Apply a verified written tenant-wide request offline")
    request.add_argument("--tenant-id", required=True)
    request.add_argument("--case-ref", required=True)
    request.add_argument("--received-at", required=True, type=datetime.fromisoformat)
    commands.add_parser("replay", help="Apply every recorded request to the offline product DB")
    commands.add_parser("cleanup-cancellations", help="Run the regular sibling-aware cancellation sweep")
    args = parser.parse_args()
    if args.command == "init-journal":
        initialize_journal()
    elif args.command == "replay":
        print(f"Replayed {asyncio.run(replay_tenant_erasures())} tenant erasures")
    elif args.command == "cleanup-cancellations":
        from scheduler import cleanup_cancelled_tenants

        print(f"Cleaned up {asyncio.run(cleanup_cancelled_tenants())} cancelled keys")
    else:
        deadline = asyncio.run(request_erasure(args.tenant_id, args.case_ref, args.received_at))
        print(f"Live erasure committed. Verify backup expiry by {deadline.isoformat()} or earlier.")


if __name__ == "__main__":
    main()
