"""Tenant-scoped immutable score and verification ledger."""
from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from jm_hosted._typing import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.contracts import UtcTimestamp
from jm_hosted.billing.metering import usage_snapshot
from jm_hosted.db.models import decisions, ledger_events, observations, spaces
from jm_hosted.models import LedgerEntry, LedgerPage, Score, Verification

from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter()
SortKey = tuple[UtcTimestamp, str, Literal["score", "verification"]]


class Cursor(BaseModel):
    tenant: str
    space: UUID
    upper: Annotated[int, Field(gt=0, le=2**63 - 1)]
    end: SortKey
    last: SortKey
    newest_first: bool = False


def _encode(raw: bytes) -> bytes:
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


def _cursor(value: Cursor, key: bytes) -> str:
    body = _encode(value.model_dump_json().encode())
    signature = _encode(hmac.digest(key, body, hashlib.sha256))
    return (body + b"." + signature).decode("ascii")


def _read_cursor(token: str, key: bytes, tenant: str, space: UUID) -> Cursor:
    try:
        body, signature = token.encode("ascii").split(b".")
        if not hmac.compare_digest(_encode(hmac.digest(key, body, hashlib.sha256)), signature):
            raise ValueError
        value = Cursor.model_validate_json(base64.urlsafe_b64decode(body + b"=" * (-len(body) % 4)))
        if value.tenant != tenant or value.space != space:
            raise ValueError
        return value
    except ValueError:
        raise HTTPException(400, "Invalid cursor") from None


async def _require_space_access(session: AsyncSession, tenant: str, space_id: UUID, request: Request) -> None:
    exists = await session.scalar(select(spaces.c.id).where(
        spaces.c.deleted_at.is_(None), spaces.c.tenant_id == tenant, spaces.c.id == str(space_id)))
    if exists is None:
        raise HTTPException(404, "Space not found")
    await require_ledger_plan(session, tenant, request)


async def require_ledger_plan(session: AsyncSession, tenant: str, request: Request) -> None:
    if getattr(request.state, "tenant_id", None) == tenant and hasattr(request.state, "plan"):
        plan, status = request.state.plan, request.state.account_status
    else:
        snapshot = await usage_snapshot(session, tenant, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
        plan, status = snapshot.plan, snapshot.account_status
    if status == "past_due":
        raise HTTPException(402, "Account past due")
    if plan == "free" and not getattr(request.state, "rate_limit_exempt", False):
        raise HTTPException(403, "Full analytics requires an eligible plan")


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


@router.get("/spaces/{space_id}/ledger", response_model=LedgerPage)
async def ledger(space_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                 limit: int = Query(50, ge=1, le=100), cursor: str | None = None, newest_first: bool = False) -> JSONResponse:
    require_role(request, {"owner"})
    store = request.app.state.store
    if store is None:
        # The development store only provisions Explorer tenants.
        if (tenant, space_id) not in request.app.state.spaces:
            raise HTTPException(404, "Space not found")
        raise HTTPException(403, "Full analytics requires an eligible plan")

    events = ledger_events.c
    order = (events.at, events.event_id, events.kind)
    scope = events.space_id == str(space_id)
    async with store.sessions() as session:
        await _require_space_access(session, tenant, space_id, request)
        key = request.app.state.settings.cursor_signing_key.strip().encode()
        position = _read_cursor(cursor, key, tenant, space_id) if cursor is not None else None
        if position is None:
            # Both maxima see the same committed rows, using their respective indexes.
            max_seq = select(func.max(events.seq)).where(scope).correlate(None).scalar_subquery()
            newest = (await session.execute(select(*order, max_seq.label("upper")).where(scope)
                                            .order_by(*(c.desc() for c in order)).limit(1))).one_or_none()
            if newest is None:
                return JSONResponse({"items": [], "next_cursor": None})
            upper = newest.upper
            end: SortKey = (_utc(newest.at), newest.event_id, newest.kind)
        else:
            upper, end = position.upper, position.end

        window = select(ledger_events).where(scope, events.seq <= upper, tuple_(*order) <= end)
        if position is not None:
            if position.newest_first != newest_first:
                raise HTTPException(400, "Cursor order mismatch")
            window = window.where(tuple_(*order) < position.last if newest_first else tuple_(*order) > position.last)
        # Limit the index range before joining the potentially large JSON payloads.
        page = window.order_by(*(c.desc() if newest_first else c for c in order)).limit(limit + 1).subquery()
        rows = (await session.execute(select(page.c.at, page.c.event_id, page.c.kind, page.c.receipt_id,
            decisions.c.reference_id, decisions.c.reference_tags,
            case((page.c.observation_id.is_(None), decisions.c.factors)).label("factors"),
            case((page.c.observation_id.is_(None), decisions.c.score_response),
                 else_=observations.c.response).label("data"))
            .select_from(page.join(decisions, decisions.c.receipt_id == page.c.receipt_id)
                         .outerjoin(observations, observations.c.id == page.c.observation_id))
            .where(decisions.c.space_id == str(space_id), decisions.c.tenant_id == tenant)
            .order_by(*(c.desc() if newest_first else c for c in (page.c.at, page.c.event_id, page.c.kind))))).all()

    items = []
    for row in rows[:limit]:
        is_score = row.kind == "score"
        entry = LedgerEntry(at=_utc(row.at), event_id=row.event_id, kind=row.kind,
            reference_id=row.reference_id, reference_tags=row.reference_tags,
            factors=receipt_factors(row.factors, tenant, str(row.receipt_id)) if is_score else None,
            data=Score.model_validate(row.data) if is_score else Verification.model_validate(row.data))
        item = entry.model_dump(mode="json")
        if entry.factors is None:
            item.pop("factors")
        items.append(item)
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = _cursor(Cursor(tenant=tenant, space=space_id, upper=upper, end=end,
                                     last=(_utc(last.at), last.event_id, last.kind), newest_first=newest_first), key)
    return JSONResponse({"items": items, "next_cursor": next_cursor})
