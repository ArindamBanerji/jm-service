"""Project-scoped, expiring text storage. Metadata rows are never purged here."""
from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import (ColumnElement, DateTime, SQLColumnExpression, delete, func, literal,
                        literal_column, or_, select, type_coerce, update)
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Domain, LabelLog, Prediction, RetainedText

logger = logging.getLogger(__name__)
PURGE_BATCH_SIZE = 500


def span_metadata(stored: object) -> list[dict[str, object]]:
    """Keep the geometry and class from historical NER annotations."""
    if not isinstance(stored, list):
        return []
    spans = []
    for span in stored:
        if not isinstance(span, dict):
            continue
        start, end, label = span.get("start"), span.get("end"), span.get("label")
        if type(start) is int and type(end) is int and isinstance(label, str):
            spans.append({"start": start, "end": end, "label": label})
    return spans


def prediction_snapshot_metadata(prediction: Prediction, *, keep_media_ref: bool = False) -> dict:
    """Project the original model annotation. Snapshot text has no retention consent or expiry."""
    stored = prediction.original_content
    content = stored.get("content") if isinstance(stored, dict) else None
    if not isinstance(content, dict):
        return {"text": None, "content": None}
    kind = content.get("content_type")
    if kind not in ("text_ner", "text_multilabel", "image_classification"):
        return {"text": None, "content": None}
    tags = content.get("tags")
    media = content.get("image_url")
    image: str | dict[str, str] | None = None
    if kind == "image_classification":
        if isinstance(media, str) and media.lower().startswith("https://"):
            image = media
        elif keep_media_ref and isinstance(media, dict):
            digest = media.get("sha256")
            if (media.get("content_ref") == str(prediction.original_label_log_id)
                    and isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest)):
                image = {"content_ref": str(prediction.original_label_log_id), "sha256": digest}
    return {"text": None, "content": {
        "content_type": kind, "image_url": image,
        "spans": span_metadata(content.get("spans")) if kind == "text_ner" else [],
        "tags": [tag for tag in tags if isinstance(tag, str)]
                if kind == "text_multilabel" and isinstance(tags, list) else [],
    }}


def utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def consent_active(project: Domain) -> bool:
    return bool(project.content_consent and project.content_consent_at
                and project.content_withdrawn_at is None)


def visible_retained_text(project: Domain, retained: RetainedText | None,
                          now: datetime | None = None) -> str | None:
    if retained is None or not consent_active(project):
        return None
    clock = now or datetime.now(timezone.utc)
    effective_expiry = min(utc(retained.expires_at),
                           utc(retained.created_at) + timedelta(days=project.content_ttl_days))
    return retained.text if effective_expiry > clock else None


async def retain_text(session: AsyncSession, row_id: UUID, source: str,
                      project: Domain) -> None:
    if not consent_active(project):
        raise ValueError("Project content consent is unavailable")
    now = datetime.now(timezone.utc)
    session.add(RetainedText(label_log_id=row_id, text=source, created_at=now,
                             expires_at=now + timedelta(days=project.content_ttl_days)))


async def copy_retained_text(session: AsyncSession, source_id: UUID, target_id: UUID,
                             project: Domain) -> None:
    """Carry a revision's original expiry forward without renewing retention."""
    retained = await session.get(RetainedText, source_id)
    if visible_retained_text(project, retained) is not None:
        assert retained is not None
        session.add(RetainedText(label_log_id=target_id, text=retained.text,
                                 created_at=retained.created_at,
                                 expires_at=min(utc(retained.expires_at), utc(retained.created_at)
                                                + timedelta(days=project.content_ttl_days))))


async def readable_text(session: AsyncSession, row: LabelLog) -> str | None:
    project = await session.scalar(select(Domain).where(
        Domain.domain_id == row.domain_id, Domain.tenant_id == row.tenant_id))
    if project is None:
        return None
    retained = await session.get(RetainedText, row.id)
    return visible_retained_text(project, retained)


def _deadline(session: AsyncSession, days: int | SQLColumnExpression[int]) -> ColumnElement[datetime]:
    """Collection instant plus whole UTC days, preserving stored microseconds."""
    if session.get_bind().dialect.name == "sqlite":
        # SQLite datetime() rounds fractional seconds. Shift only the ISO date.
        date = func.date(func.substr(RetainedText.created_at, 1, 10), func.printf("+%d days", days))
        return type_coerce(date.concat(func.substr(RetainedText.created_at, 11)), DateTime(timezone=True))
    duration = literal(days) if isinstance(days, int) else days
    return RetainedText.created_at + duration * literal_column("INTERVAL '24 hours'")


async def cap_retained_lifetimes(session: AsyncSession, project: Domain, days: int) -> None:
    """Caller holds the project write lock. Persist the cap for every existing revision."""
    deadline = _deadline(session, min(project.content_ttl_days, days))
    labels = select(LabelLog.id).where(LabelLog.domain_id == project.domain_id,
                                       LabelLog.tenant_id == project.tenant_id)
    await session.execute(update(RetainedText).where(
        RetainedText.label_log_id.in_(labels), RetainedText.expires_at > deadline,
    ).values(expires_at=deadline).execution_options(synchronize_session=False))


async def _purge_batch(session: AsyncSession, project_id: UUID | None, clock: datetime,
                       after: UUID | None) -> tuple[UUID | None, Counter[str]]:
    # The policy deadline also covers legacy rows whose stored expiry was never capped.
    query = select(RetainedText.label_log_id, Domain.id).join(
        LabelLog, LabelLog.id == RetainedText.label_log_id).join(
        Domain, Domain.domain_id == LabelLog.domain_id).where(
        Domain.tenant_id == LabelLog.tenant_id, or_(
            RetainedText.expires_at <= clock, Domain.content_consent.is_(False),
            Domain.content_consent_at.is_(None), Domain.content_withdrawn_at.is_not(None),
            _deadline(session, Domain.content_ttl_days) <= clock))
    if project_id is not None:
        query = query.where(Domain.id == project_id)
    if after is not None:
        query = query.where(RetainedText.label_log_id > after)
    query = query.order_by(RetainedText.label_log_id).limit(PURGE_BATCH_SIZE)
    if session.get_bind().dialect.name == "postgresql":
        # An hourly worker may defer busy rows. A withdrawal must drain its project.
        query = query.with_for_update(of=RetainedText, skip_locked=project_id is None)
    rows = (await session.execute(query)).all()
    if not rows:
        return None, Counter()
    owners = {row_id: str(owner) for row_id, owner in rows}
    removed = await session.scalars(delete(RetainedText).where(
        RetainedText.label_log_id.in_(owners.keys())).returning(RetainedText.label_log_id))
    after = rows[-1][0] if len(rows) == PURGE_BATCH_SIZE else None
    return after, Counter(owners[row_id] for row_id in removed)


async def purge_expired_content(session: AsyncSession, project_id: UUID | None = None,
                                now: datetime | None = None) -> dict[str, int]:
    """Drain a scoped purge inside the caller's policy or withdrawal transaction."""
    clock = now or datetime.now(timezone.utc)
    counts: Counter[str] = Counter()
    after = None
    while True:
        after, batch = await _purge_batch(session, project_id, clock, after)
        counts.update(batch)
        if after is None:
            return dict(counts)


async def run_purge() -> dict[str, int]:
    """Worker entry point: commit erasure before reporting metadata-only counts."""
    from db.connection import AsyncSessionLocal

    clock = datetime.now(timezone.utc)
    counts: Counter[str] = Counter()
    after = None
    while True:
        async with AsyncSessionLocal.begin() as session:
            after, batch = await _purge_batch(session, None, clock, after)
        counts.update(batch)
        if after is None:
            break
    for project_id, count in counts.items():
        logger.info("Expired project text purged", extra={"project_id": project_id,
                                                          "purge_count": count})
    return dict(counts)


if __name__ == "__main__":
    asyncio.run(run_purge())
