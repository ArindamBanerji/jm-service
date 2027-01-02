"""Read-only projections of framework-tagged receipts in the authenticated workspace."""
from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import aclosing
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import RowMapping, any_, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import decisions, observations, spaces
from jm_hosted.routers.ledger import require_ledger_plan
from jm_hosted.routers.runs import csv_line, reported_counts
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter(prefix="/brain/api/integrations", tags=["Integrations"])


class Run(BaseModel):
    run_id: str
    space_id: str
    space_name: str
    date: datetime
    rows_scored: int = 0
    rows_verified: int = 0
    rows_failed: int | None = None
    status: str = "Awaiting verification"


class Connection(BaseModel):
    framework: Literal["ragas"] = "ragas"
    space_id: str
    space_name: str
    metrics: list[str]
    categories: list[str]
    last_run: Run | None = None


async def _session(request: Request, response: Response, tenant: str = Depends(tenant_id)) -> AsyncIterator[AsyncSession]:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        raise HTTPException(403, "Full analytics requires an eligible plan")
    async with request.app.state.store.sessions() as session:
        await require_ledger_plan(session, tenant, request)
        response.headers["Cache-Control"] = "no-store"
        yield session


def _tags_match(session: AsyncSession, *values: str):
    tags = decisions.c.reference_tags
    if session.get_bind().dialect.name == "sqlite":
        items = func.json_each(tags).table_valued("value")
        return select(1).select_from(items).where(items.c.value.in_(values)).correlate(decisions).exists()
    return or_(*(literal(value) == any_(tags) for value in values))


async def _rows(session: AsyncSession, tenant: str, space_id: UUID | None,
                run_id: str | None = None) -> AsyncGenerator[tuple[str | None, RowMapping], None]:
    d, s, o = decisions.c, spaces.c, observations.c
    verdict = (select(o.verdict).where(o.receipt_id == d.receipt_id)
               .order_by((o.verdict == "NO_LABEL").asc(), o.verified_at.desc()).limit(1).scalar_subquery())
    query = (select(d.space_id, s.name, s.config["factors"].label("metrics"), d.receipt_id,
                    d.reference_tags, d.category, d.scored_at, verdict.label("verdict"))
             .select_from(decisions.join(spaces, d.space_id == s.id))
             .where(d.tenant_id == tenant, s.tenant_id == tenant, s.deleted_at.is_(None),
                    _tags_match(session, "framework-ragas", "framework:ragas"))
             .order_by(d.scored_at.desc(), d.receipt_id.desc()))
    if space_id is not None:
        query = query.where(d.space_id == str(space_id))
    if run_id is not None:
        query = query.add_columns(d.factors, d.action, d.score_response["confidence"].label("confidence"))
        query = query.where(_tags_match(session, "run-" + run_id, "run:" + run_id))
    result = await session.stream(query.execution_options(yield_per=256))
    try:
        async for row in result.mappings():
            tags = row["reference_tags"]
            frameworks = {t[10:] for t in tags if t.startswith(("framework-", "framework:"))}
            runs = {t[4:] for t in tags if t.startswith(("run-", "run:")) and len(t) > 4}
            if frameworks == {"ragas"}:
                key = runs.pop() if len(runs) == 1 else None
                if run_id is None or key == run_id:
                    yield key, row
    finally:
        await result.close()


async def _history(session: AsyncSession, tenant: str, space_id: UUID | None) -> tuple[list[Connection], list[Run]]:
    runs: dict[tuple[str, str], Run] = {}
    connections: dict[str, Connection] = {}
    summaries: dict[tuple[str, str], tuple[int, int]] = {}
    async for run_id, row in _rows(session, tenant, space_id):
        sid = str(row["space_id"])
        if sid not in connections:
            connections[sid] = Connection(space_id=sid, space_name=row["name"],
                                          metrics=row["metrics"], categories=[])
        connection = connections[sid]
        if row["category"] not in connection.categories:
            connection.categories.append(row["category"])
        if run_id is None:
            continue
        key = (sid, run_id)
        counts = reported_counts(row["reference_tags"])
        if counts is not None:
            summaries.setdefault(key, counts)  # Newest receipt first.
        if key not in runs:
            date = row["scored_at"]
            runs[key] = Run(run_id=run_id, space_id=sid, space_name=row["name"],
                            date=date if date.tzinfo else date.replace(tzinfo=timezone.utc))
        run = runs[key]
        run.rows_scored += 1
        run.rows_verified += int(row["verdict"] in {"CONFIRM", "OVERRIDE"})
        if connection.last_run is None:
            connection.last_run = run
    for key, run in runs.items():
        if key in summaries:
            total, failed = summaries[key]
            if run.rows_scored + failed == total:
                run.rows_failed = failed
        if run.rows_verified:
            run.status = "Verified" if run.rows_verified == run.rows_scored else "Partially verified"
    return list(connections.values()), list(runs.values())


@router.get("", response_model=list[Connection])
async def integrations(tenant: str = Depends(tenant_id), session: AsyncSession = Depends(_session)):
    connected, _ = await _history(session, tenant, None)
    return connected


@router.get("/{framework}/runs", response_model=list[Run])
async def history(framework: Literal["ragas"], space_id: UUID | None = None,
                  tenant: str = Depends(tenant_id), session: AsyncSession = Depends(_session)):
    _, runs = await _history(session, tenant, space_id)
    return runs


@router.get("/{framework}/runs/{run_id}/export", response_class=Response,
            responses={200: {"content": {"text/csv": {}}}})
async def export(framework: Literal["ragas"], run_id: str, space_id: UUID | None = None,
                 tenant: str = Depends(tenant_id), session: AsyncSession = Depends(_session)) -> Response:
    # Validate ambiguity and ownership before sending download headers.
    selected = None
    async with aclosing(_rows(session, tenant, space_id, run_id)) as candidates:
        async for _, row in candidates:
            if selected is not None and selected != row["space_id"]:
                raise HTTPException(409, "Select a space to export this run")
            selected = row["space_id"]
            if space_id is not None:
                break
    if selected is None:
        raise HTTPException(404, "Run not found")
    sid = UUID(str(selected))

    async def chunks() -> AsyncIterator[str]:
        first = True
        async with aclosing(_rows(session, tenant, sid, run_id)) as rows:
            async for _, row in rows:
                metrics = row["metrics"]
                if first:
                    yield csv_line(["receipt_id", "date", "category", "action", "confidence",
                                    "verification", *["factor_" + name for name in metrics]])
                    first = False
                factors = receipt_factors(row["factors"], tenant, str(row["receipt_id"]))
                date = row["scored_at"]
                timestamp = date if date.tzinfo else date.replace(tzinfo=timezone.utc)
                values: Sequence[float | None] = [None] * len(metrics)
                if factors is not None and len(factors) == len(metrics):
                    values = factors
                yield csv_line([row["receipt_id"], timestamp.isoformat(), row["category"], row["action"],
                                row["confidence"], row["verdict"] or "Unverified", *values])

    return StreamingResponse(chunks(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="ragas-run.csv"', "Cache-Control": "no-store"})
