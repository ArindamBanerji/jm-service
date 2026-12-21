"""Judgment-capital estimates and graduation-ledger audit endpoints."""
from __future__ import annotations

import csv
import io
from collections import Counter
from jm_hosted.timing import parse_timestamp
from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from jm_hosted._typing import Request
from fastapi.responses import Response
from pydantic import Field, FiniteFloat
from sqlalchemy import func, insert, select, update

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import decisions, observations, judgment_capital_configs, graduation_ledger
from jm_hosted.models import Wire
from jm_hosted.routers.dashboard import _context, _space_config
from jm_hosted.scoring.graduation import GraduationLedger
from jm_hosted.scoring.judgment_capital import JudgmentCapitalCalculator

router = APIRouter()
PAGE_MAX = 100


class CapitalConfigIn(Wire):
    cost_per_error: dict[str, FiniteFloat] = Field(default_factory=dict)
    replacement_cost_per_decision: FiniteFloat = Field(default=50.0, ge=0)
    accuracy_without_learning: float = Field(default=0.55, ge=0, le=1)
    decisions_per_year: int = Field(default=2000, ge=0, le=2**31 - 1)


def _default_capital_config() -> dict[str, Any]:
    return {
        "cost_per_error": {}, "replacement_cost_per_decision": 50.0,
        "accuracy_without_learning": 0.55, "decisions_per_year": 2000,
    }


async def _capital_config(request: Request, tenant: str, space_id: UUID) -> dict[str, Any]:
    if request.app.state.store is None:
        saved = request.app.state.judgment_capital_configs.get((tenant, space_id))
        return {**_default_capital_config(), **(dict(saved) if saved else {})}
    async with request.app.state.store.sessions() as session:
        row = (await session.execute(select(judgment_capital_configs).where(
            judgment_capital_configs.c.tenant_id == tenant,
            judgment_capital_configs.c.space_id == str(space_id)))).mappings().first()
    if row is None:
        return _default_capital_config()
    return {"cost_per_error": dict(row["cost_per_error"] or {}),
            "replacement_cost_per_decision": float(row["replacement_cost_per_decision"]),
            "accuracy_without_learning": float(row["accuracy_without_learning"]),
            "decisions_per_year": int(row["decisions_per_year"])}


async def _save_capital_config(request: Request, tenant: str, space_id: UUID, config: dict[str, Any]) -> None:
    if request.app.state.store is None:
        request.app.state.judgment_capital_configs[(tenant, space_id)] = dict(config)
        return
    async with request.app.state.store.space_write(tenant, exclusive=True) as session:
        existing = (await session.execute(select(judgment_capital_configs.c.space_id).where(
            judgment_capital_configs.c.tenant_id == tenant,
            judgment_capital_configs.c.space_id == str(space_id)))).scalar()
        values = {"tenant_id": tenant, "space_id": str(space_id), **config,
                  "updated_at": datetime.now(timezone.utc)}  # TIMING-SAFE: server-owned UTC timestamp
        if existing is None:
            await session.execute(insert(judgment_capital_configs).values(values))
        else:
            await session.execute(update(judgment_capital_configs).where(
                judgment_capital_configs.c.tenant_id == tenant,
                judgment_capital_configs.c.space_id == str(space_id)).values(values))


def _capital_inputs(rows: list[Any], finals: dict[UUID, str], verified_at: dict[UUID, datetime]) -> tuple[int, dict[str, Any], dict[str, int], list[float]]:
    verified_rows = [row for row in rows if finals.get(row.receipt_id) in {"CONFIRM", "OVERRIDE"}]
    categories: dict[str, dict[str, int]] = {}
    contributors: Counter[str] = Counter()
    # Use three consecutive UTC calendar months, including months with zero verifications.
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    current_month = now.year * 12 + now.month - 1
    months = [0.0, 0.0, 0.0]
    for row in verified_rows:
        category = str(row.category)
        item = categories.setdefault(category, {"verified": 0, "confirmed": 0})
        item["verified"] += 1
        item["confirmed"] += finals.get(row.receipt_id) == "CONFIRM"
        if row.agent_id:
            contributors[str(row.agent_id)] += 1
        verified_time = verified_at.get(row.receipt_id)
        if verified_time:
            moment = _utc(verified_time)
            age = current_month - (moment.year * 12 + moment.month - 1)
            if 0 <= age < 3:
                months[2 - age] += 1
    accuracy = {category: {**item, "accuracy": item["confirmed"] / item["verified"] if item["verified"] else 0.0}
                for category, item in categories.items()}
    return len(verified_rows), accuracy, dict(contributors), months


@router.get("/spaces/{space_id}/judgment-capital")
async def judgment_capital(space_id: UUID, request: Request,
                           tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    space, rows, finals = await _context(request, tenant, space_id)
    config = await _capital_config(request, tenant, space_id)
    if request.app.state.store is None:
        verified_at = {receipt: saved["at"] for (receipt, _), saved in request.app.state.observations.items()
                       if saved["response"].verdict != "NO_LABEL"}
    else:
        async with request.app.state.store.sessions() as session:
            times = await session.execute(select(observations.c.receipt_id, observations.c.verified_at)
                .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
                .where(decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                       observations.c.verdict != "NO_LABEL"))
            verified_at = {UUID(str(key)): stamp for key, stamp in times}
    total, accuracy, contributors, months = _capital_inputs(rows, finals, verified_at)
    result = JudgmentCapitalCalculator(
        total_verified=total, accuracy_by_category=accuracy,
        cost_per_error=config["cost_per_error"],
        replacement_cost_per_decision=config["replacement_cost_per_decision"],
        accuracy_without_learning=config["accuracy_without_learning"],
        contributors=contributors, verified_by_month=months,
        decisions_per_year=config["decisions_per_year"],
    ).calculate()
    result["space_id"] = str(space.id if hasattr(space, "id") else space["id"])
    return result


@router.put("/spaces/{space_id}/judgment-capital/config")
async def put_judgment_capital_config(space_id: UUID, payload: CapitalConfigIn,
                                      request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    await _context(request, tenant, space_id)
    if any(value < 0 for value in payload.cost_per_error.values()):
        raise HTTPException(422, "cost_per_error values must be nonnegative")
    config = payload.model_dump()
    await _save_capital_config(request, tenant, space_id, config)
    return {"space_id": str(space_id), "config": config, "estimate": True}


async def _graduation_rows(request: Request, tenant: str, space_id: UUID,
                           category: str | None = None, start: datetime | None = None,
                           end: datetime | None = None, limit: int = PAGE_MAX,
                           cursor: str | None = None) -> tuple[list[dict[str, Any]], str | None]:
    try:
        offset = int(cursor or "0")
        if not 0 <= offset <= 2**63 - 1:
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Invalid graduation cursor") from None
    if request.app.state.store is None:
        ledger = request.app.state.graduation_ledgers.get((tenant, space_id), GraduationLedger())
        items = [record.as_dict() for record in ledger.records]
        if category:
            items = [item for item in items if item["category_id"] == category]
        if start:
            items = [item for item in items if parse_timestamp(item["timestamp"]) >= start]
        if end:
            items = [item for item in items if parse_timestamp(item["timestamp"]) <= end]
        page = items[offset:offset + limit]
        return page, str(offset + limit) if offset + limit < len(items) else None
    query = select(graduation_ledger).where(
        graduation_ledger.c.tenant_id == tenant, graduation_ledger.c.space_id == str(space_id))
    if category:
        query = query.where(graduation_ledger.c.category_id == category)
    if start:
        query = query.where(graduation_ledger.c.timestamp >= start)
    if end:
        query = query.where(graduation_ledger.c.timestamp <= end)
    async with request.app.state.store.sessions() as session:
        rows = list((await session.execute(query.order_by(
            graduation_ledger.c.timestamp, graduation_ledger.c.id).offset(offset).limit(limit + 1))).mappings())
    page_rows = rows[:limit]
    return [dict({k: v for k, v in row.items() if k != "evidence_json"}, id=str(row["id"]), space_id=str(row["space_id"]), tenant_id=str(row["tenant_id"]),
                 receipt_id=str(row["receipt_id"]) if row["receipt_id"] else None,
                 timestamp=_utc(row["timestamp"]).isoformat(), evidence_snapshot=row["evidence_json"])
            for row in page_rows], str(offset + limit) if len(rows) > limit else None


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def _latest_transitions(request: Request, tenant: str, space_id: UUID) -> dict[str, dict[str, Any]]:
    if request.app.state.store is None:
        ledger = request.app.state.graduation_ledgers.get((tenant, space_id), GraduationLedger())
        return {row.category_id: row.as_dict() for row in ledger.records}
    c = graduation_ledger.c
    ranked = select(c.category_id, c.new_level, c.timestamp, func.row_number().over(
        partition_by=c.category_id, order_by=(c.timestamp.desc(), c.id.desc())).label("position")
    ).where(c.tenant_id == tenant, c.space_id == str(space_id)).subquery()
    async with request.app.state.store.sessions() as session:
        rows = (await session.execute(select(ranked).where(ranked.c.position == 1))).mappings()
        return {str(row["category_id"]): {"new_level": row["new_level"], "timestamp": _utc(row["timestamp"]).isoformat()}
                for row in rows}


@router.get("/spaces/{space_id}/graduation")
async def graduation(space_id: UUID, request: Request,
                     category: str | None = Query(default=None),
                     start_date: date | None = Query(default=None), end_date: date | None = Query(default=None),
                     limit: int = Query(default=50, ge=1, le=PAGE_MAX), cursor: str | None = None,
                     tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    space, _, _ = await _context(request, tenant, space_id)
    config = _space_config(space)
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "start_date must precede or equal end_date")
    start = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc) if start_date else None
    end = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc) if end_date else None
    items, next_cursor = await _graduation_rows(request, tenant, space_id, category, start, end, limit, cursor)
    latest = await _latest_transitions(request, tenant, space_id)
    levels = {c: latest[c]["new_level"] if c in latest else "SHADOW" for c in config.categories}
    return {"space_id": str(space_id), "items": items, "current_levels": levels,
            "next_cursor": next_cursor, "limit": limit}


@router.get("/spaces/{space_id}/graduation/export")
async def graduation_export(space_id: UUID, request: Request,
                            format: Literal["json", "csv"] = Query(default="json"),
                            tenant: str = Depends(tenant_id)) -> Any:
    await _context(request, tenant, space_id)
    items, next_cursor = await _graduation_rows(request, tenant, space_id, limit=PAGE_MAX, cursor=None)
    while next_cursor is not None:
        page, next_cursor = await _graduation_rows(request, tenant, space_id, limit=PAGE_MAX, cursor=next_cursor)
        if not page:
            break
        items.extend(page)
    if format == "json":
        return {"space_id": str(space_id), "items": items, "format": "json"}
    output = io.StringIO()
    fields = ["id", "category_id", "previous_level", "new_level", "timestamp", "trigger", "receipt_id", "evidence_snapshot"]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for item in items:
        writer.writerow({field: item.get(field, "") for field in fields})
    return Response(content=output.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=graduation-{space_id}.csv"})


@router.get("/spaces/{space_id}/graduation/summary")
async def graduation_summary(space_id: UUID, request: Request,
                             tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    space, rows, _ = await _context(request, tenant, space_id)
    config = _space_config(space)
    latest = await _latest_transitions(request, tenant, space_id)
    items: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    for category in config.categories:
        last = latest.get(category)
        current = last["new_level"] if last else "SHADOW"
        since = parse_timestamp(last["timestamp"]) if last else None
        decisions_since = sum(1 for row in rows if row.category == category and (since is None or _utc(row.scored_at) > since))
        items.append({"category_id": category, "current_level": current,
                      "days_at_level": round((now - since).total_seconds() / 86400, 3) if since else 0.0,
                      "decisions_since_last_transition": decisions_since,
                      "next_threshold": {"verified_count": 20, "wilson_lower_bound": 0.70} if current == "SHADOW"
                      else ({"verified_count": 80, "wilson_lower_bound": 0.90} if current == "PROPOSE" else None)})
    return {"space_id": str(space_id), "items": items}


__all__ = ["router"]
