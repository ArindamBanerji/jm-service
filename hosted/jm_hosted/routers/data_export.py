"""Owner-only, bounded-memory exports of retained decisions and their observations."""
from __future__ import annotations

import csv
import io
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from datetime import timezone
from heapq import nsmallest
from typing import Any, Literal
from uuid import UUID

from anyio import CancelScope
from starlette.types import Send
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.feature_gate import access_plan, gate
from jm_hosted.db.models import decisions, observations, spaces
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter()
FIELDS = ("receipt_id", "reference_id", "scored_at", "category", "action", "factors", "score", "outcome")
PAGE_SIZE = 128


async def _rows(request: Request, tenant: str, sid: UUID) -> AsyncGenerator[dict[str, Any], None]:
    state = request.app.state
    if state.store is None:
        last = -1
        while True:
            with state.write_lock:
                page = nsmallest(PAGE_SIZE, (d for d in state.decisions.values() if
                    d.tenant == tenant and d.space_id == sid and d.receipt_id.int > last),
                    key=lambda d: d.receipt_id.int)
            if not page:
                return
            ids = {row.receipt_id for row in page}
            with state.write_lock:
                scores = {s["response"].receipt_id: s["response"].model_dump(mode="json")
                          for (owner, space, _), s in state.scores.items()
                          if owner == tenant and space == sid and s["response"].receipt_id in ids}
            for d in page:
                record = dict(receipt_id=str(d.receipt_id), reference_id=None if d.tenant_zdr else d.reference_id,
                              action=d.recommended_action, scored_at=d.scored_at, category=d.category,
                              factors=None if d.tenant_zdr else d.factors, score=scores.get(d.receipt_id))
                after: str | None = None
                while True:
                    with state.write_lock:
                        if (tenant, sid) not in state.spaces or d.receipt_id not in state.decisions:
                            break
                        outcomes = nsmallest(PAGE_SIZE, ((eid, o["response"]) for (rid, eid), o
                            in state.observations.items() if rid == d.receipt_id and (after is None or eid > after)),
                            key=lambda item: item[0])
                    if not outcomes and after is None:
                        yield {**record, "outcome": None}
                    for eid, result in outcomes:
                        yield {**record, "outcome": result.model_dump(mode="json")}
                    if len(outcomes) < PAGE_SIZE:
                        break
                    after = outcomes[-1][0]
            last = page[-1].receipt_id.int
    else:
        dcols = decisions.c
        query = select(dcols.receipt_id, dcols.reference_id, dcols.scored_at, dcols.category,
                       dcols.action, dcols.factors, dcols.score_response.label("score"),
                       observations.c.response.label("outcome")).select_from(decisions.join(
                       spaces, spaces.c.id == dcols.space_id).outerjoin(observations,
                       observations.c.receipt_id == dcols.receipt_id)).where(
                       dcols.space_id == str(sid), dcols.tenant_id == tenant,
                       spaces.c.deleted_at.is_(None)).order_by(dcols.scored_at, dcols.receipt_id, observations.c.id)
        async with state.store.sessions() as session:
            stream = await session.stream(query.execution_options(yield_per=PAGE_SIZE))
            try:
                async for item in stream.mappings():
                    row = dict(item)
                    row["factors"] = receipt_factors(row["factors"], tenant, str(row["receipt_id"]))
                    yield row
            finally:
                await stream.close()


def _csv_line(fields: list[Any]) -> str:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    cells = []
    for field in fields:
        if isinstance(field, (dict, list, tuple)):
            field = json.dumps(field, ensure_ascii=False)
        if isinstance(field, str) and field.lstrip().startswith(("=", "+", "-", "@")):
            field = "'" + field
        cells.append(field)
    writer.writerow(cells)
    return buf.getvalue()


class ExportStream(StreamingResponse):
    """Release the database cursor even when sending a chunk is interrupted."""

    def __init__(self, content: AsyncGenerator[str, None], media_type: str, filename: str) -> None:
        self._content = content
        super().__init__(content, media_type=media_type, headers={
            "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})

    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            with CancelScope(shield=True):
                await self._content.aclose()


@router.get("/spaces/{space_id}/export")
async def export_space(space_id: UUID, request: Request, format: Literal["csv", "json"] = "csv",
                       tenant: str = Depends(tenant_id)) -> StreamingResponse:
    require_role(request, {"owner"})
    gate.require(access_plan(request), "export_" + format)
    state = request.app.state
    if state.store is None:
        exists = (tenant, space_id) in state.spaces
    else:
        exists = await state.store.space(tenant, str(space_id)) is not None
    if not exists:
        raise HTTPException(404, "Space not found")

    async def content() -> AsyncGenerator[str, None]:
        yield _csv_line(list(FIELDS)) if format == "csv" else "["
        first = True
        async with aclosing(_rows(request, tenant, space_id)) as rows:
            async for row in rows:
                stamp = row["scored_at"]
                row["scored_at"] = (stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else
                                    stamp.astimezone(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                if format == "csv":
                    yield _csv_line([row[k] for k in FIELDS])
                else:
                    yield ("" if first else ",") + json.dumps(row, ensure_ascii=False, default=str)
                    first = False
        if format == "json":
            yield "]"
    return ExportStream(content(), "text/csv" if format == "csv" else "application/json",
                        f"decisions-{space_id}.{format}")
