"""Tenant-scoped temporal queries over entity history and conservation state."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select

from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions, entities, entity_links, entity_timeline, observations

router = APIRouter()
PAGE_MAX = 100


def _parse_window(from_dt: datetime, to_dt: datetime) -> tuple[datetime, datetime]:
    if from_dt.tzinfo is None or to_dt.tzinfo is None or from_dt >= to_dt:
        raise HTTPException(422, "from and to must be ordered timezone-aware timestamps")
    return from_dt.astimezone(timezone.utc), to_dt.astimezone(timezone.utc)


def _cursor_key(cursor: str) -> tuple[datetime, str]:
    try:
        stamp, event_id = cursor.split("|", 1)
        return datetime.fromisoformat(stamp).astimezone(timezone.utc), event_id
    except (ValueError, TypeError):
        return datetime.min.replace(tzinfo=timezone.utc), cursor


def _cursor_value(row: Any) -> str:
    return f"{row['created_at'].astimezone(timezone.utc).isoformat()}|{row['id']}"


def _memory_space(request: Request, tenant: str, space_id: UUID) -> Any:
    space = request.app.state.spaces.get((tenant, space_id))
    if space is None:
        raise HTTPException(404, "Space not found")
    return space


def _timeline_item(row: Any, entity: Any | None = None) -> dict[str, Any]:
    data = dict(row.get("event_data") or {})
    return {"entity_id": UUID(str(row["entity_id"])), "event_type": row["event_type"],
            "timestamp": row.get("created_at"), "before_state": data.get("before_state"),
            "after_state": data.get("after_state", (entity or {}).get("state") if entity else None),
            "event_id": UUID(str(row["id"])) if row.get("id") else None,
            "source": row.get("source")}


@router.get("/spaces/{space_id}/timeline")
async def timeline(space_id: UUID, request: Request, from_dt: datetime = Query(alias="from"),
                   to_dt: datetime = Query(alias="to"), limit: int = Query(default=50, ge=1, le=PAGE_MAX),
                   cursor: str | None = None, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    start, end = _parse_window(from_dt, to_dt)
    if request.app.state.store is None:
        _memory_space(request, tenant, space_id)
        rows: list[dict[str, Any]] = []
        for (owner, entity_id), entity in request.app.state.entities.items():
            if owner != tenant or str(entity.get("space_id")) != str(space_id):
                continue
            for event in request.app.state.entity_timeline.get((tenant, entity_id), []):
                stamp = event.get("created_at")
                if stamp is not None and start <= stamp < end:
                    rows.append({**event, "entity_id": entity_id})
        rows.sort(key=lambda item: (item.get("created_at"), str(item.get("id"))))
        if cursor:
            after = _cursor_key(cursor)
            rows = [row for row in rows if (row.get("created_at"), str(row.get("id"))) > after]
        page = rows[:limit]
        next_cursor = _cursor_value(page[-1]) if len(rows) > limit else None
        return {"items": [_timeline_item(row, request.app.state.entities.get((tenant, row["entity_id"])))
                          for row in page], "next_cursor": next_cursor}
    async with request.app.state.store.sessions() as session:
        space = (await session.execute(select(entities.c.id).where(
            entities.c.tenant_id == tenant, entities.c.space_id == str(space_id)).limit(1))).first()
        if space is None:
            # A space without entities is still valid; the decisions table is the
            # authoritative scope check for persistent installations.
            from jm_hosted.db.models import spaces
            if (await session.execute(select(spaces.c.id).where(
                spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)))).first() is None:
                raise HTTPException(404, "Space not found")
        query = select(entity_timeline).join(entities, entities.c.id == entity_timeline.c.entity_id).where(
            entities.c.tenant_id == tenant, entities.c.space_id == str(space_id),
            entity_timeline.c.created_at >= start, entity_timeline.c.created_at < end)
        if cursor:
            after_stamp, after_id = _cursor_key(cursor)
            query = query.where((entity_timeline.c.created_at > after_stamp) |
                                ((entity_timeline.c.created_at == after_stamp) & (entity_timeline.c.id > after_id)))
        rows = list((await session.execute(query.order_by(entity_timeline.c.created_at, entity_timeline.c.id)
                     .limit(limit + 1))).mappings())
    page = rows[:limit]
    return {"items": [_timeline_item(row) for row in page],
            "next_cursor": _cursor_value(page[-1]) if len(rows) > limit else None}


@router.get("/entities/{entity_id}/validity")
async def entity_validity(entity_id: UUID, request: Request,
                          tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    if request.app.state.store is None:
        entity = request.app.state.entities.get((tenant, entity_id))
        if entity is None:
            raise HTTPException(404, "Entity not found")
        rows = [row for row in request.app.state.entity_links.values()
                if row["tenant_id"] == tenant and
                (row["source_entity_id"] == entity_id or row["target_entity_id"] == entity_id)]
    else:
        async with request.app.state.store.sessions() as session:
            if (await session.execute(select(entities.c.id).where(
                    entities.c.id == str(entity_id), entities.c.tenant_id == tenant))).first() is None:
                raise HTTPException(404, "Entity not found")
            rows = list((await session.execute(select(entity_links).where(
                entity_links.c.tenant_id == tenant,
                (entity_links.c.source_entity_id == str(entity_id)) |
                (entity_links.c.target_entity_id == str(entity_id))))).mappings())
    return {"items": [{"relationship_id": UUID(str(row["id"])),
                       "linked_entity_id": UUID(str(row["target_entity_id"] if str(row["source_entity_id"]) == str(entity_id)
                                                     else row["source_entity_id"])),
                       "rel_type": row["link_type"], "valid_from": row.get("activated_at") or row.get("created_at"),
                       "valid_to": None} for row in rows]}


def _accuracy_rows(decisions_rows: list[Any], observations_by_receipt: dict[str, Any], start: datetime,
                   end: datetime) -> list[dict[str, Any]]:
    grouped: dict[str, list[bool]] = {}
    for decision in decisions_rows:
        stamp = decision.get("scored_at")
        if stamp is None or not start <= stamp < end:
            continue
        observation = observations_by_receipt.get(str(decision["receipt_id"]))
        if observation is None or observation.get("verdict") == "NO_LABEL":
            continue
        grouped.setdefault(str(decision["category"]), []).append(observation["verdict"] == "CONFIRM")
    return [{"category": category, "verified": len(values),
             "accuracy": sum(values) / len(values) if values else None}
            for category, values in sorted(grouped.items())]


@router.get("/spaces/{space_id}/diff")
async def space_diff(space_id: UUID, request: Request, from_dt: datetime = Query(alias="from"),
                     to_dt: datetime = Query(alias="to"), tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    start, end = _parse_window(from_dt, to_dt)
    if request.app.state.store is None:
        _memory_space(request, tenant, space_id)
        added: list[str] = []
        changed: list[str] = []
        for (owner, entity_id), entity in request.app.state.entities.items():
            if owner != tenant or str(entity.get("space_id")) != str(space_id):
                continue
            if start <= entity.get("created_at", start) < end:
                added.append(str(entity_id))
            elif start <= entity.get("updated_at", start) < end:
                changed.append(str(entity_id))
        relationships = [str(row["id"]) for row in request.app.state.entity_links.values()
                         if row["tenant_id"] == tenant and start <= row.get("created_at", start) < end]
        decisions_rows = [row for row in request.app.state.decisions.values()
                          if row.tenant == tenant and row.space_id == space_id]
        observations_by_receipt = {str(receipt): saved["response"] for (receipt, _), saved in request.app.state.observations.items()
                                   if saved["response"].verdict != "NO_LABEL"}
        accuracy = []
        for category in sorted({row.category for row in decisions_rows}):
            values = [observations_by_receipt[str(row.receipt_id)].verdict == "CONFIRM"
                      for row in decisions_rows if row.category == category and str(row.receipt_id) in observations_by_receipt
                      and start <= row.scored_at < end]
            if values:
                accuracy.append({"category": category, "verified": len(values), "accuracy": sum(values) / len(values)})
        regimes = [row for row in request.app.state.regime_detector.events(tenant, space_id)
                   if start <= row["detected_at"] < end]
        return {"entities_added": added, "entities_removed": [], "relationships_changed": relationships,
                "accuracy_shifts": accuracy, "gate_status_changes": [], "regime_events": regimes}
    async with request.app.state.store.sessions() as session:
        from jm_hosted.db.models import spaces
        if (await session.execute(select(spaces.c.id).where(
                spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)))).first() is None:
            raise HTTPException(404, "Space not found")
        entity_rows = list((await session.execute(select(entities).where(
            entities.c.tenant_id == tenant, entities.c.space_id == str(space_id),
            entities.c.created_at >= start, entities.c.created_at < end))).mappings())
        relationship_rows = list((await session.execute(select(entity_links).where(
            entity_links.c.tenant_id == tenant, entity_links.c.created_at >= start,
            entity_links.c.created_at < end))).mappings())
        decision_rows = list((await session.execute(select(decisions).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id)))).mappings())
        observation_rows = list((await session.execute(select(observations).where(
            observations.c.receipt_id.in_([row["receipt_id"] for row in decision_rows])))).mappings()) if decision_rows else []
    accuracy = _accuracy_rows(decision_rows, {str(row["receipt_id"]): row for row in observation_rows}, start, end)
    return {"entities_added": [str(row["id"]) for row in entity_rows], "entities_removed": [],
            "relationships_changed": [str(row["id"]) for row in relationship_rows],
            "accuracy_shifts": accuracy, "gate_status_changes": [], "regime_events": []}
