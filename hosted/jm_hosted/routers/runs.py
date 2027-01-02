"""Tenant-scoped analytics over issued receipts and saved verification snapshots."""
from __future__ import annotations

import csv
import hmac
from collections.abc import AsyncIterator
from datetime import datetime
from io import StringIO
from statistics import StatisticsError, correlation
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import decisions, ledger_events, observations, spaces
from jm_hosted.models import Gate, Opaque, Wire
from jm_hosted.routers.ledger import Cursor, SortKey, _cursor, _read_cursor, _require_space_access, _utc, require_ledger_plan
from jm_hosted.storage.entity_snapshot import receipt_factors

router = APIRouter()
RunStatus = Literal["complete", "partial", "in_progress"]
TAG_ALIASES = {"entity": "entity_id", "version": "framework_version", "dataset": "dataset_revision",
               "row": "row_index", "total": "total_rows"}


class ListRuns(Wire):
    space_id: UUID
    framework: Opaque | None = None
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=4096)


class Run(Wire):
    """First issuance is the observed start. Lifecycle and failure fields need writer-supplied tags."""

    run_id: str
    framework: str | None = None
    framework_version: str | None = None
    dataset_revision: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    total_rows: int | None = None
    scored: int = 0
    verified: int = 0
    failed: int | None = None
    status: RunStatus | None = None


class RunPage(Wire):
    items: list[Run]
    next_cursor: str | None


class Item(Wire):
    receipt_id: UUID
    row_index: int | None
    entity_id: str | None
    category: str
    factors: dict[str, float]
    action: str
    confidence: float
    tier: str
    verified: bool
    executed_action: str | None
    evidence_id: str | None
    observed_at: datetime | None


class Detail(Run):
    space_id: UUID
    config: dict[str, list[str]]
    rows: list[Item]
    gate_states: dict[str, Gate]


class Compare(Wire):
    run_ids: Annotated[list[Opaque], Field(min_length=2, max_length=2)]
    space_id: UUID


class Comparison(Wire):
    matched_count: int
    run1_only: int
    run2_only: int
    agreements: int
    disagreements: int
    per_factor_correlation: dict[str, float | None]


class Change(Wire):
    timestamp: datetime
    category: str
    old_state: str
    new_state: str
    trigger_decision_id: UUID
    verified_count: int
    correct_count: int
    threshold: float | None


def authorized_store(request: Request, tenant: str = Depends(tenant_id)) -> str:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        raise HTTPException(403, "Full analytics requires an eligible plan")
    return tenant


def tag(tags: list[str], name: str) -> str | None:
    names = {name, TAG_ALIASES.get(name, name)}
    values = {v[len(n)+1:] for n in names for v in tags
              if len(v) > len(n)+1 and v.startswith((n + ":", n + "-"))}
    return values.pop() if len(values) == 1 else None


def member(session: AsyncSession, run: str) -> Any:
    tags = decisions.c.reference_tags
    values = ["run:" + run, "run-" + run]
    if session.get_bind().dialect.name == "postgresql":
        return tags.overlap(values)
    entries = func.json_each(tags).table_valued("value")
    return select(entries.c.value).where(entries.c.value.in_(values)).exists()


def reported_counts(tags: list[str]) -> tuple[int, int] | None:
    value = tag(tags, "result")
    if value:
        total, _, failed = value.partition("_")
        if total.isascii() and total.isdigit() and failed.isascii() and failed.isdigit():
            if 0 <= int(failed) < int(total):
                return int(total), int(failed)
    return None


async def resolve(session: AsyncSession, request: Request, tenant: str, run: str,
                  space: UUID | None) -> UUID:
    await require_ledger_plan(session, tenant, request)
    query = select(decisions.c.space_id).join(spaces, spaces.c.id == decisions.c.space_id).where(
        decisions.c.tenant_id == tenant, spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None),
        member(session, run)).distinct().limit(2)
    if space is not None:
        query = query.where(decisions.c.space_id == str(space))
    ids = (await session.scalars(query)).all()
    if not ids:
        raise HTTPException(404, "Run not found")
    if len(ids) > 1:
        raise HTTPException(409, "Specify space_id for this run")
    return UUID(ids[0])


async def records(session: AsyncSession, tenant: str, sid: UUID, run: str | None = None,
                  upper: int | None = None) -> AsyncIterator[Any]:
    d, o = decisions.c, observations.c
    final = o.verdict != "NO_LABEL"
    query = select(d.receipt_id, d.reference_tags, d.scored_at, o.evidence_id)
    if run is not None:
        query = query.add_columns(d.category, d.factors, d.action, d.score_response,
                                  o.executed_action, o.observed_at)
    if upper is not None:
        events = select(ledger_events.c.event_id).where(ledger_events.c.space_id == str(sid),
                                                       ledger_events.c.seq <= upper)
        query = query.where(d.receipt_id.in_(events.where(ledger_events.c.observation_id.is_(None))))
        final = and_(final, o.id.in_(events.where(ledger_events.c.observation_id.is_not(None))))
    query = query.select_from(decisions.outerjoin(observations, and_(o.receipt_id == d.receipt_id, final)))
    query = query.where(d.tenant_id == tenant, d.space_id == str(sid)).order_by(d.scored_at, d.receipt_id)
    if run is not None:
        query = query.where(member(session, run))
    stream = await session.stream(query.execution_options(yield_per=128))
    try:
        async for row in stream:
            if run is None or tag(row.reference_tags, "run") == run:
                yield row
    finally:
        await stream.close()


def accumulate(runs: dict[str, Run], row: Any) -> None:
    tags = row.reference_tags
    rid = tag(tags, "run")
    if rid is None:
        return
    if rid not in runs:
        runs[rid] = Run(run_id=rid, started_at=_utc(row.scored_at))
    run = runs[rid]
    run.scored += 1
    run.verified += int(row.evidence_id is not None)
    run.framework = tag(tags, "framework") or run.framework
    run.framework_version = tag(tags, "version") or run.framework_version
    run.dataset_revision = tag(tags, "dataset") or run.dataset_revision
    for field in ("total", "failed"):
        value = tag(tags, field)
        if value and value.isascii() and value.isdigit():
            if field == "total":
                run.total_rows = int(value)
            else:
                run.failed = int(value)
    status = tag(tags, "status")
    counts = reported_counts(tags)
    if counts:
        run.total_rows, run.failed = counts
        status = "partial" if run.failed else "complete"
    if run.failed is not None and run.total_rows is not None and run.scored + run.failed > run.total_rows:
        # A later issuance superseded this snapshot without publishing a new one.
        run.failed = None
        run.status = None
        run.completed_at = None
        status = None
    if status in ("complete", "partial", "in_progress"):
        run.status = cast(RunStatus, status)
        run.completed_at = _utc(row.scored_at) if status == "complete" else None


@router.post("/runs/list")
async def list_runs(body: ListRuns, request: Request, tenant: str = Depends(authorized_store)) -> RunPage:
    async with request.app.state.store.sessions() as session:
        sid = body.space_id
        await _require_space_access(session, tenant, sid, request)
        key = hmac.digest(request.app.state.settings.cursor_signing_key.strip().encode(),
                          ("runs/" + (body.framework or "")).encode(), "sha256")
        pos = _read_cursor(body.cursor, key, tenant, sid) if body.cursor is not None else None
        upper = pos.upper if pos else await session.scalar(select(func.max(ledger_events.c.seq)).where(
            ledger_events.c.space_id == str(sid)))
        groups: dict[str, Run] = {}
        if upper:
            async for row in records(session, tenant, sid, upper=upper):
                accumulate(groups, row)
    items = sorted(groups.values(), key=lambda r: (r.started_at, r.run_id), reverse=True)
    eligible = [r for r in items if (not body.framework or r.framework == body.framework)
                and (not pos or (r.started_at, r.run_id) < pos.last[:2])]
    cursor = None
    if len(eligible) > body.limit:
        last = eligible[body.limit - 1]
        boundary: SortKey = (last.started_at, last.run_id, "score")
        cursor = _cursor(Cursor(tenant=tenant, space=sid, upper=upper, last=boundary, end=boundary), key)
    return RunPage(items=eligible[:body.limit], next_cursor=cursor)


async def axes(session: AsyncSession, tenant: str, sid: UUID) -> dict[str, list[str]]:
    config = await session.scalar(select(spaces.c.config).where(spaces.c.id == str(sid),
                                                               spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None)))
    if config is None:
        raise HTTPException(404, "Space not found")
    return {k: config[k] for k in ("actions", "categories", "factors")}


def item(row: Any, tenant: str, factors: list[str]) -> Item:
    vector = receipt_factors(row.factors, tenant, str(row.receipt_id))
    index = tag(row.reference_tags, "row")
    entity = tag(row.reference_tags, "entity")
    # R1's original entity identity is a 40-digit hex digest. New adapters send
    # the same bits in an alphabetic encoding to keep numeric PII out of references.
    if entity and entity.startswith("hx_") and len(entity) == 43 and set(entity[3:]) <= set("ghijklmnopqrstuv"):
        entity = entity[3:].translate(str.maketrans("ghijklmnopqrstuv", "0123456789abcdef"))
    return Item(receipt_id=row.receipt_id, row_index=int(index) if index and index.isdigit() else None,
                entity_id=entity, category=row.category,
                factors=dict(zip(factors, vector, strict=True)) if vector is not None else {},
                action=row.action, confidence=row.score_response["confidence"], tier=row.score_response["tier"],
                verified=row.evidence_id is not None, executed_action=row.executed_action,
                evidence_id=row.evidence_id, observed_at=_utc(row.observed_at) if row.observed_at else None)


async def gates(session: AsyncSession, tenant: str, sid: UUID, until: datetime | None = None
                ) -> AsyncIterator[Any]:
    o, d = observations.c, decisions.c
    query = select(o.verified_at, o.receipt_id, o.response).select_from(observations.join(
        decisions, o.receipt_id == d.receipt_id)).where(d.tenant_id == tenant, d.space_id == str(sid))
    if until is not None:
        query = query.where(o.verified_at <= until)
    # Commit sequence resolves equal verification timestamps across a category.
    query = query.join(ledger_events, and_(ledger_events.c.observation_id == o.id,
                                           ledger_events.c.space_id == str(sid)))
    stream = await session.stream(query.order_by(o.verified_at, ledger_events.c.seq).execution_options(yield_per=128))
    try:
        async for row in stream:
            if row.response.get("gate"):
                yield row
    finally:
        await stream.close()


@router.get("/runs/{run_id}")
async def detail(run_id: Opaque, request: Request, space_id: UUID | None = None,
                 tenant: str = Depends(authorized_store)) -> Detail:
    async with request.app.state.store.sessions() as session:
        sid = await resolve(session, request, tenant, run_id, space_id)
        config = await axes(session, tenant, sid)
        groups: dict[str, Run] = {}
        rows = []
        end = None
        async for row in records(session, tenant, sid, run_id):
            accumulate(groups, row)
            rows.append(item(row, tenant, config["factors"]))
            end = row.scored_at  # Records are ordered by issue time. Reviews may arrive days later.
        if run_id not in groups:
            raise HTTPException(404, "Run not found")
        states: dict[str, Gate] = {}
        async for snapshot in gates(session, tenant, sid, groups[run_id].completed_at or end):
            gate = Gate.model_validate(snapshot.response["gate"])
            states[gate.category] = gate
        return Detail(**groups[run_id].model_dump(), space_id=sid, rows=rows, config=config, gate_states=states)


def csv_line(values: list[Any]) -> str:
    out = StringIO(newline="")
    csv.writer(out).writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                              else v for v in values])
    return out.getvalue()


@router.get("/runs/{run_id}/export", response_class=StreamingResponse,
            responses={200: {"content": {"text/csv": {}}}})
async def export(run_id: Opaque, request: Request, space_id: UUID | None = None,
                 tenant: str = Depends(authorized_store)) -> StreamingResponse:
    store = request.app.state.store
    async with store.sessions() as session:
        sid = await resolve(session, request, tenant, run_id, space_id)
        names = (await axes(session, tenant, sid))["factors"]

    async def chunks() -> AsyncIterator[str]:
        yield csv_line(["row_index", "entity_id", "category", *names, "action", "confidence", "tier",
                        "verified", "executed_action", "evidence_id", "observed_at"])
        async with store.sessions() as session:
            async for row in records(session, tenant, sid, run_id):
                r = item(row, tenant, names)
                yield csv_line([r.row_index, r.entity_id, r.category, *(r.factors.get(n) for n in names),
                                r.action, r.confidence, r.tier, r.verified, r.executed_action, r.evidence_id,
                                r.observed_at.isoformat() if r.observed_at else None])
    return StreamingResponse(chunks(), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="run-{run_id}.csv"',
                                      "Cache-Control": "no-store"})


@router.post("/runs/compare")
async def compare(body: Compare, request: Request, tenant: str = Depends(authorized_store)) -> Comparison:
    async with request.app.state.store.sessions() as session:
        sid = body.space_id
        if body.run_ids[0] == body.run_ids[1]:
            raise HTTPException(422, "Choose two distinct runs")
        await _require_space_access(session, tenant, sid, request)
        names = (await axes(session, tenant, sid))["factors"]
        pairs = []
        for rid in body.run_ids:
            await resolve(session, request, tenant, rid, sid)
            by_entity: dict[str, Item] = {}
            async for row in records(session, tenant, sid, rid):
                r = item(row, tenant, names)
                if r.entity_id is None:
                    continue
                if r.entity_id in by_entity:
                    raise HTTPException(409, "Ambiguous entity within run")
                by_entity[r.entity_id] = r
            pairs.append(by_entity)
    left, right = pairs
    shared = left.keys() & right.keys()
    agree = sum(left[e].action == right[e].action for e in shared)
    correlations: dict[str, float | None] = {}
    for name in names:
        keys = [e for e in shared if name in left[e].factors and name in right[e].factors]
        try:
            correlations[name] = correlation([left[e].factors[name] for e in keys],
                                             [right[e].factors[name] for e in keys])
        except StatisticsError:
            correlations[name] = None
    return Comparison(matched_count=len(shared), run1_only=len(left)-len(shared), run2_only=len(right)-len(shared),
                      agreements=agree, disagreements=len(shared)-agree, per_factor_correlation=correlations)


@router.get("/gates/{space_id}/history")
async def history(space_id: UUID, request: Request, tenant: str = Depends(authorized_store)) -> list[Change]:
    async with request.app.state.store.sessions() as session:
        await _require_space_access(session, tenant, space_id, request)
        states: dict[str, str] = {}
        changes = []
        async for row in gates(session, tenant, space_id):
            g = row.response["gate"]
            category, status = g["category"], g["status"]
            previous = states.get(category)
            if previous is not None and previous != status:
                changes.append(Change(timestamp=_utc(row.verified_at), category=category, old_state=previous,
                                      new_state=status, trigger_decision_id=row.receipt_id, verified_count=g["verified"],
                                      correct_count=round((g["q"] or 0) * g["verified"]), threshold=g["theta"]))
            states[category] = status
        return changes
