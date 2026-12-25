"""Accuracy in final-verification order, independent of the score-time timeline."""
from collections import deque
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Select, and_, case, func, or_, select, true

from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions, ledger_events, observations, spaces

WINDOW = 50
FINALS = ("CONFIRM", "OVERRIDE")


class AccuracyPoint(BaseModel):
    verified_count: int
    verified_at: datetime
    cumulative_confirmed: int
    cumulative_accuracy: float
    rolling_n: int
    rolling_confirmed: int
    rolling_accuracy: float


class AccuracyHistory(BaseModel):
    total_verified: int
    points: list[AccuracyPoint]


def _point(n: int, at: datetime, confirmed: int, recent: int) -> AccuracyPoint:
    size = min(n, WINDOW)
    utc = at.astimezone(timezone.utc) if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return AccuracyPoint(verified_count=n, verified_at=utc, cumulative_confirmed=confirmed,
                         cumulative_accuracy=confirmed / n, rolling_n=size,
                         rolling_confirmed=recent, rolling_accuracy=recent / size)


def _memory(request: Request, tenant: str, space_id: UUID, limit: int) -> AccuracyHistory:
    state = request.app.state
    with state.write_lock:
        if (tenant, space_id) not in state.spaces:
            raise HTTPException(404, "Space not found")
        # Verification writes enforce one final per receipt and replay by evidence ID.
        finals = sorted(
            (saved["at"], receipt, saved["response"].verdict)
            for (receipt, _), saved in state.observations.items()
            if saved["response"].verdict in FINALS
            and (decision := state.decisions.get(receipt)) is not None
            and decision.space_id == space_id and decision.tenant == tenant
        )
    total = len(finals)
    window: deque[int] = deque(maxlen=WINDOW)
    confirmed = 0
    points = []
    for i, (at, _, verdict) in enumerate(finals):
        correct = int(verdict == "CONFIRM")
        confirmed += correct
        window.append(correct)
        if total <= limit or i * (limit - 1) % (total - 1) < limit - 1:
            points.append(_point(i + 1, at, confirmed, sum(window)))
    return AccuracyHistory(total_verified=total, points=points)


def _history_query(tenant: str, space_id: UUID, limit: int) -> Select[Any]:
    d, o, e = decisions.c, observations.c, ledger_events.c
    sid = str(space_id)
    # A semi-join preserves one row per final (one_final_label), even on ledger replay.
    events = select(e.observation_id).where(e.space_id == sid, e.observation_id.is_not(None))
    order = (o.verified_at, o.receipt_id)
    correct = case((o.verdict == "CONFIRM", 1), else_=0)
    series = select(
        o.verified_at, func.row_number().over(order_by=order).label("n"),
        func.count().over().label("total"),
        func.sum(correct).over(order_by=order, rows=(None, 0)).label("confirmed"),
        func.sum(correct).over(order_by=order, rows=(1 - WINDOW, 0)).label("recent"),
    ).select_from(observations.join(decisions, o.receipt_id == d.receipt_id)).where(
        d.tenant_id == tenant, d.space_id == sid, o.verdict.in_(FINALS), o.id.in_(events)
    ).subquery()
    s = series.c
    # Select the first ordinal in each equally spaced bucket, including the last.
    keep = (s.n - 1) * (limit - 1) % func.nullif(s.total - 1, 0) < limit - 1
    sampled = select(series).where(or_(s.total <= limit, keep)).subquery()
    # A visible empty space yields one null row. A missing or deleted space yields none.
    return select(sampled).select_from(spaces.outerjoin(sampled, true())).where(and_(
        spaces.c.id == sid, spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None)
    )).order_by(sampled.c.n)


async def accuracy_history(space_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                           max_points: int = Query(200, ge=2, le=500)) -> AccuracyHistory:
    store = request.app.state.store
    if store is None:
        return _memory(request, tenant, space_id, max_points)
    async with store.sessions() as session:
        rows = (await session.execute(_history_query(tenant, space_id, max_points))).all()
    if not rows:
        raise HTTPException(404, "Space not found")
    return AccuracyHistory(total_verified=rows[0].total or 0, points=[
        _point(row.n, row.verified_at, row.confirmed, row.recent) for row in rows if row.n is not None
    ])
