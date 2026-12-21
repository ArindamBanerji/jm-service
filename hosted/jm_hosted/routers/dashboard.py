"""Tenant-scoped aggregation endpoints for the JM management dashboard."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from jm_hosted._typing import Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, case, func, insert, select, update

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.connectors import CONNECTOR_REGISTRY
from jm_hosted.db.models import decisions, entities as entity_table, entity_links, entity_timeline, observations, spaces
from jm_hosted.routers.feedback import feedback_events
from jm_hosted.models import Space, SpaceCreate
from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.scorer_wrapper import importance_prior
from jm_hosted.scoring.entity_importance import importance_from_scorer
from jm_hosted.scoring.oracle import Decision
from jm_hosted.middleware.request_log import RequestLogBuffer

from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.storage.entity_snapshot import receipt_factors
from jm_hosted.storage import flows

router = APIRouter()


class FeedbackResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["confirm", "override", "skip"]


class MergeResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["merge", "reject", "defer"]


def _now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


def _space_config(space: Any) -> SpaceCreate:
    if isinstance(space, Space):
        return space.config
    return SpaceCreate.model_validate(space["config"])


def _space_payload(space: Any) -> dict[str, Any]:
    config = _space_config(space)
    identifier = space.id if isinstance(space, Space) else space["id"]
    name = config.name if isinstance(space, Space) else str(space["name"])
    revision = space.revision if isinstance(space, Space) else int(space.get("revision") or 0)
    return {"id": str(identifier), "name": name, "status": "ACTIVE", "revision": revision,
            "categories": list(config.categories), "actions": list(config.actions), "factors": list(config.factors)}


def _memory_space(request: Request, tenant: str, space_id: UUID | None) -> Space:
    rows = [space for (owner, _), space in request.app.state.spaces.items() if owner == tenant]
    rows.sort(key=lambda space: str(space.id))
    if space_id is not None:
        row = next((space for space in rows if space.id == space_id), None)
    else:
        row = rows[0] if rows else None
    if row is None:
        raise HTTPException(404, "Space not found")
    return cast(Space, row)


def _memory_decisions(request: Request, tenant: str, space_id: UUID) -> list[Decision]:
    rows = [decision for decision in request.app.state.decisions.values()
            if decision.tenant == tenant and decision.space_id == space_id]
    return sorted(rows, key=lambda decision: (decision.scored_at, str(decision.receipt_id)))


def _finals(request: Request) -> dict[UUID, str]:
    return {UUID(str(receipt)): str(verdict) for receipt, verdict in request.app.state.finals.items()}


def _forced_closed(request: Request, tenant: str, space_id: UUID, category: str) -> bool:
    if (tenant, space_id, category) in getattr(request.app.state, "regime_closed", set()):
        return True
    qualification = getattr(request.app.state, "qualification_engine", None)
    return bool(qualification is not None and not qualification.gate_allowed(tenant, space_id))


def _gate_for(request: Request, tenant: str, space: Any, category: str,
              decisions_for_space: Iterable[Decision], finals: Mapping[UUID, str]) -> Any:
    scoped = [decision for decision in decisions_for_space if decision.category == category]
    evidence_policy = space.evidence_policy if isinstance(space, Space) else str(space.get("evidence_policy", "reported"))
    return category_gate(category, scoped, finals,
                         forced_closed=_forced_closed(request, tenant, UUID(str(space.id if isinstance(space, Space) else space["id"])), category),
                         empty_basis="attested" if evidence_policy == "attested_only" else "reported")


def _category_accuracy(category_decisions: Iterable[Decision], finals: Mapping[UUID, str]) -> tuple[int, int]:
    verified = [finals[decision.receipt_id] for decision in category_decisions if decision.receipt_id in finals]
    return verified.count("CONFIRM"), len(verified)


def _accuracy(confirmed: int, verified: int) -> float | None:
    return round(confirmed / verified, 6) if verified else None


async def _category_rows(request: Request, tenant: str, space: Any, rows: list[Decision],
                   finals: Mapping[UUID, str]) -> list[dict[str, Any]]:
    config = _space_config(space)
    space_id = space.id if isinstance(space, Space) else UUID(str(space["id"]))
    if request.app.state.store is not None:
        view = await flows.gate(request.app.state.store, tenant, space_id, request)
    else:
        from jm_hosted.routers.gate import get_gate
        view = await get_gate(space_id, request, tenant)
    current_gates = {gate.category: gate for gate in view.categories}
    output: list[dict[str, Any]] = []
    for category in config.categories:
        scoped = [decision for decision in rows if decision.category == category]
        confirmed, verified = _category_accuracy(scoped, finals)
        gate = current_gates[category]
        accuracy = _accuracy(confirmed, verified)
        output.append({"category": category, "total_decisions": len(scoped), "verified": verified,
                       "confirmed": confirmed, "accuracy": accuracy, "accuracy_pct": round(accuracy * 100, 2) if accuracy is not None else None,
                       "gate_status": gate.status, "theta_min": gate.theta, "signal": gate.signal})
    return output


async def _db_context(request: Request, tenant: str, space_id: UUID | None) -> tuple[dict[str, Any], list[Decision], dict[UUID, str]]:
    async with request.app.state.store.sessions() as session:
        query = select(spaces).where(spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None))
        if space_id is not None:
            query = query.where(spaces.c.id == str(space_id))
        space = (await session.execute(query.order_by(spaces.c.id).limit(1))).mappings().first()
        if space is None:
            raise HTTPException(404, "Space not found")
        selected_id = str(space["id"])
        decision_rows = list((await session.execute(select(decisions).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == selected_id))).mappings())
        observation_rows = list((await session.execute(select(
            observations.c.receipt_id, observations.c.verdict
        ).join(decisions, decisions.c.receipt_id == observations.c.receipt_id).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == selected_id,
            observations.c.verdict != "NO_LABEL"))).mappings())
    converted: list[Decision] = []
    for row in decision_rows:
        factors = receipt_factors(row.get("factors"), tenant, str(row["receipt_id"])) or []
        converted.append(Decision(tenant=tenant, space_id=UUID(str(row["space_id"])), receipt_id=UUID(str(row["receipt_id"])),
                                 reference_id=str(row["reference_id"]), scored_at=row["scored_at"].replace(tzinfo=timezone.utc) if row["scored_at"].tzinfo is None else row["scored_at"], category=str(row["category"]),
                                 factors=tuple(float(value) for value in factors), recommended_action=str(row["action"]),
                                 cold_action=str(row["cold_action"]), confidence=float((row.get("score_response") or {}).get("confidence", 0.0)),
                                 entity_id=UUID(str(row["entity_id"])) if row.get("entity_id") else None,
                                 agent_id=UUID(str(row["agent_id"])) if row.get("agent_id") else None, epoch=int(row.get("epoch") or 0)))
    finals = {UUID(str(row["receipt_id"])): str(row["verdict"]) for row in observation_rows if row["verdict"] != "NO_LABEL"}
    return dict(space), sorted(converted, key=lambda decision: (decision.scored_at, str(decision.receipt_id))), finals


async def _context(request: Request, tenant: str, space_id: UUID | None) -> tuple[Any, list[Decision], dict[UUID, str]]:
    if request.app.state.store is not None:
        return await _db_context(request, tenant, space_id)
    space = _memory_space(request, tenant, space_id)
    return space, _memory_decisions(request, tenant, space.id), _finals(request)


def _timeline(request: Request, tenant: str, space: Any, rows: list[Decision], finals: Mapping[UUID, str]) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    running_confirmed = 0
    running_verified = 0
    for decision in rows[-100:]:
        verdict = finals.get(decision.receipt_id)
        if verdict is not None:
            running_verified += 1
            running_confirmed += verdict == "CONFIRM"
        gate = _gate_for(request, tenant, space, decision.category, rows[:rows.index(decision) + 1], finals)
        accuracy = _accuracy(running_confirmed, running_verified)
        points.append({"receipt_id": str(decision.receipt_id), "timestamp": decision.scored_at.isoformat(),
                       "category": decision.category, "action": decision.recommended_action,
                       "verified": verdict is not None, "correct": verdict == "CONFIRM" if verdict is not None else None,
                       "verdict": verdict, "running_accuracy": accuracy,
                       "running_accuracy_pct": round(accuracy * 100, 2) if accuracy is not None else None,
                       "signal": gate.signal, "theta_min": gate.theta, "gate_status": gate.status})
    return points


def _recent(rows: list[Decision], finals: Mapping[UUID, str], limit: int) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for decision in reversed(rows[-limit:]):
        verdict = finals.get(decision.receipt_id)
        output.append({"receipt_id": str(decision.receipt_id), "reference_id": decision.reference_id,
                       "timestamp": decision.scored_at.isoformat(), "category": decision.category,
                       "action": decision.recommended_action, "confidence": round(decision.confidence, 6),
                       "verified": verdict is not None, "correct": verdict == "CONFIRM" if verdict is not None else None,
                       "verdict": verdict})
    return output


async def _summary(request: Request, tenant: str, space_id: UUID) -> dict[str, Any]:
    """Card metrics without receipt payloads or a second computation of the gate."""
    cut = _now() - timedelta(days=7)
    start = cut - timedelta(days=7)
    store = request.app.state.store
    if store is None:
        _memory_space(request, tenant, space_id)
        rows = _memory_decisions(request, tenant, space_id)
        finals = _finals(request)
        total = len(rows)
        confirmed, verified = _category_accuracy(rows, finals)
        recent = _accuracy(*_category_accuracy((d for d in rows if d.scored_at >= cut), finals))
        previous = _accuracy(*_category_accuracy((d for d in rows if start <= d.scored_at < cut), finals))
    else:
        verdict = observations.c.verdict
        correct = case((verdict == "CONFIRM", 1.0), (verdict == "OVERRIDE", 0.0))
        at = decisions.c.scored_at
        # The one_final_label index gives each receipt at most one matching observation.
        source = spaces.outerjoin(decisions, and_(spaces.c.id == decisions.c.space_id,
                                  spaces.c.tenant_id == decisions.c.tenant_id)).outerjoin(
            observations, and_(decisions.c.receipt_id == observations.c.receipt_id, verdict != "NO_LABEL"))
        query = select(func.count(decisions.c.receipt_id), func.count(verdict),
                       func.count(case((verdict == "CONFIRM", 1))),
                       func.avg(case((at >= cut, correct))),
                       func.avg(case((and_(at >= start, at < cut), correct)))).select_from(source).where(
            spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)
        ).group_by(spaces.c.id)
        async with store.sessions() as session:
            row = (await session.execute(query)).one_or_none()
        if row is None:
            raise HTTPException(404, "Space not found")
        total, verified, confirmed, recent, previous = row
    return {"total_decisions": total, "verified": verified, "accuracy": _accuracy(confirmed, verified),
            "trend_7d": float(recent) - float(previous) if recent is not None and previous is not None else None}


@router.get("/overview")
async def overview(request: Request, tenant: str = Depends(tenant_id), space_id: UUID | None = None,
                   summary_only: bool = False) -> dict[str, Any]:
    if summary_only and space_id is not None:
        return await _summary(request, tenant, space_id)
    space, rows, finals = await _context(request, tenant, space_id)
    categories = await _category_rows(request, tenant, space, rows, finals)
    confirmed, verified = _category_accuracy(rows, finals)
    gates = [row["gate_status"] for row in categories]
    gate_status = "OPEN" if gates and all(status == "OPEN" for status in gates) else "CLOSED"
    payload = {"space": _space_payload(space), "total_decisions": len(rows), "verified": verified,
               "accuracy": _accuracy(confirmed, verified), "accuracy_pct": round(confirmed / verified * 100, 2) if verified else None,
               "conservation": "GREEN" if gate_status == "OPEN" else "RED", "gate_status": gate_status,
               "pending": len(rows) - verified, "categories": categories}
    return {**payload, "stats": {key: payload[key] for key in ("total_decisions", "verified", "accuracy", "conservation", "gate_status", "pending")}}


@router.get("/accuracy-by-category")
async def accuracy_by_category(request: Request, tenant: str = Depends(tenant_id), space_id: UUID | None = None) -> dict[str, Any]:
    space, rows, finals = await _context(request, tenant, space_id)
    items = await _category_rows(request, tenant, space, rows, finals)
    return {"space_id": str(space.id if isinstance(space, Space) else space["id"]), "items": items, "categories": items}


@router.get("/gate-timeline")
async def gate_timeline(request: Request, tenant: str = Depends(tenant_id), space_id: UUID | None = None) -> dict[str, Any]:
    space, rows, finals = await _context(request, tenant, space_id)
    items = _timeline(request, tenant, space, rows, finals)
    return {"space_id": str(space.id if isinstance(space, Space) else space["id"]), "items": items, "points": items}


@router.get("/recent-decisions")
async def recent_decisions(request: Request, tenant: str = Depends(tenant_id),
                           limit: int = Query(default=20, ge=1, le=100), space_id: UUID | None = None) -> dict[str, Any]:
    space, rows, finals = await _context(request, tenant, space_id)
    items = _recent(rows, finals, limit)
    return {"space_id": str(space.id if isinstance(space, Space) else space["id"]), "items": items, "limit": limit}


def _value(row: Any, key: str, default: Any = None) -> Any:
    return row.get(key, default) if isinstance(row, Mapping) else getattr(row, key, default)


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else (str(value) if value is not None else None)


def _entity_id(row: Any) -> str:
    return str(_value(row, "id"))


def _entity_name(row: Any) -> str:
    return str(_value(row, "display_name") or _value(row, "name") or _value(row, "entity_type") or "Unnamed entity")


def _entity_decisions(rows: Iterable[Any], entity_id: str) -> list[Any]:
    return [row for row in rows if str(_value(row, "entity_id")) == entity_id]


def _decision_stats(rows: Iterable[Any], finals: Mapping[UUID, str]) -> tuple[int, int, int, float | None, str | None]:
    decisions_for_entity = list(rows)
    verified = 0
    confirmed = 0
    last: Any = None
    for decision in decisions_for_entity:
        stamp = _value(decision, "scored_at")
        if stamp is not None and (last is None or stamp > last):
            last = stamp
        receipt = _value(decision, "receipt_id")
        verdict = finals.get(UUID(str(receipt))) if receipt is not None else None
        if verdict is not None:
            verified += 1
            confirmed += verdict == "CONFIRM"
    accuracy = round(confirmed / verified, 6) if verified else None
    return len(decisions_for_entity), verified, confirmed, accuracy, _iso(last)


def _entity_item(row: Any, decision_rows: Iterable[Any], finals: Mapping[UUID, str],
                 timeline_rows: Iterable[Any] = ()) -> dict[str, Any]:
    decisions_count, verified, confirmed, accuracy, last_decision = _decision_stats(decision_rows, finals)
    updated = _value(row, "updated_at") or _value(row, "created_at")
    last_activity = last_decision
    if updated is not None and (last_activity is None or str(updated) > last_activity):
        last_activity = _iso(updated)
    timeline_stamps = [_value(event, "created_at") for event in timeline_rows if _value(event, "created_at") is not None]
    if timeline_stamps:
        timeline_last = max(timeline_stamps)
        if last_activity is None or str(timeline_last) > last_activity:
            last_activity = _iso(timeline_last)
    return {
        "id": _entity_id(row), "name": _entity_name(row), "display_name": _entity_name(row),
        "entity_type": str(_value(row, "entity_type") or "unknown"),
        "space_id": str(_value(row, "space_id")) if _value(row, "space_id") else None,
        "decisions": decisions_count, "total_decisions": decisions_count,
        "verified": verified, "confirmed": confirmed, "accuracy": accuracy,
        "accuracy_pct": round(accuracy * 100, 2) if accuracy is not None else None,
        "last_activity": last_activity, "revision": int(_value(row, "revision") or 0),
    }


async def _entity_context(request: Request, tenant: str) -> tuple[list[Any], list[Any], dict[UUID, str]]:
    if request.app.state.store is None:
        rows = [row for (owner, _), row in request.app.state.entities.items() if owner == tenant]
        decisions_for_tenant = [row for row in request.app.state.decisions.values()
                                if _value(row, "tenant") == tenant]
        return rows, decisions_for_tenant, _finals(request)
    async with request.app.state.store.sessions() as session:
        rows = list((await session.execute(select(entity_table).where(
            entity_table.c.tenant_id == tenant))).mappings())
        decisions_for_tenant = list((await session.execute(select(decisions).where(
            decisions.c.tenant_id == tenant))).mappings())
        observation_rows = list((await session.execute(select(
            observations.c.receipt_id, observations.c.verdict
        ).join(decisions, decisions.c.receipt_id == observations.c.receipt_id).where(
            decisions.c.tenant_id == tenant, observations.c.verdict != "NO_LABEL"))).mappings())
    finals = {UUID(str(row["receipt_id"])): str(row["verdict"])
              for row in observation_rows if row["verdict"] != "NO_LABEL"}
    return rows, decisions_for_tenant, finals


def _memory_timeline(request: Request, tenant: str, entity_id: str,
                     decisions_for_entity: Iterable[Any]) -> list[dict[str, Any]]:
    entity_uuid = UUID(entity_id)
    events = list(request.app.state.entity_timeline.get((tenant, entity_uuid), []))
    known_receipts = {str(_value(event, "receipt_id")) for event in events
                      if _value(event, "receipt_id") is not None}
    for decision in decisions_for_entity:
        receipt = _value(decision, "receipt_id")
        if receipt is not None and str(receipt) not in known_receipts:
            events.append({"id": uuid4(), "event_type": "scored", "event_data": {
                "receipt_id": str(receipt), "category": _value(decision, "category")},
                "source": "api", "created_at": _value(decision, "scored_at"),
                "receipt_id": receipt})
    return events


def _timeline_item(row: Any) -> dict[str, Any]:
    data = dict(_value(row, "event_data", {}) or {})
    timestamp = _value(row, "created_at")
    return {
        "id": str(_value(row, "id")) if _value(row, "id") is not None else None,
        "event_type": str(_value(row, "event_type") or "updated"),
        "timestamp": _iso(timestamp), "source": str(_value(row, "source") or "api"),
        "event_data": data, "receipt_id": str(_value(row, "receipt_id") or data.get("receipt_id"))
        if (_value(row, "receipt_id") or data.get("receipt_id")) else None,
        "valid_from": _iso(timestamp), "valid_to": None,
    }


def _factor_items(request: Request, tenant: str, row: Any, decision_rows: list[Any]) -> list[dict[str, Any]]:
    entity_id = UUID(_entity_id(row))
    space_id_value = _value(row, "space_id")
    space = request.app.state.spaces.get((tenant, UUID(str(space_id_value)))) if space_id_value else None
    config = space.config if isinstance(space, Space) else None
    factors = list(getattr(config, "factors", ())) if config is not None else []
    scorer = None
    if space_id_value:
        space_id = UUID(str(space_id_value))
        scorers = getattr(request.app.state, "scorers", {})
        scorer = scorers.get((tenant, space_id, entity_id)) or scorers.get((tenant, space_id))
    if scorer is not None and factors and config is not None and config.categories:
        try:
            support = sum(1 for decision in decision_rows if _value(decision, "receipt_id") in request.app.state.finals)
            prior = importance_prior(config, scorer)
            projection = importance_from_scorer(
                scorer, prior, factors=factors, category=config.categories[0],
                category_index=0, supported_final_count=support, minimum_support=20)
            items = projection.as_dict()["items"]
            if items:
                return [{**item, "importance": item["absolute_displacement"]} for item in items]
        except (AttributeError, IndexError, TypeError, ValueError):
            pass
    history = _value(row, "factor_timeline", []) or []
    totals: dict[str, list[float]] = {}
    for event in history:
        for name, value in dict(event.get("factors") or {}).items():
            try:
                totals.setdefault(str(name), []).append(float(value))
            except (TypeError, ValueError):
                continue
    names = factors or sorted(totals)
    items = []
    for name in names:
        values = totals.get(name, [])
        displacement = sum(values) / len(values) if values else 0.0
        items.append({"factor": name, "displacement": round(displacement, 6),
                      "absolute_displacement": round(abs(displacement), 6),
                      "importance": round(abs(displacement), 6), "missing": not bool(values),
                      "defaulted": not bool(values)})
    items.sort(key=lambda item: (-item["importance"], item["factor"]))
    return cast(list[dict[str, Any]], items)


def _pattern_links(request: Request, tenant: str, entity_id: str,
                   rows_by_id: Mapping[str, Any]) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    for pattern in getattr(request.app.state, "dream_patterns", {}).get(tenant, []):
        source, target = str(pattern.get("source_entity_id")), str(pattern.get("target_entity_id"))
        if entity_id not in {source, target}:
            continue
        linked_id = target if source == entity_id else source
        linked = rows_by_id.get(linked_id)
        links.append({"linked_entity_id": linked_id, "linked_entity_name": _entity_name(linked) if linked else linked_id,
                      "link_type": str(pattern.get("link_type") or "pattern"),
                      "strength": pattern.get("strength"), "confidence": pattern.get("strength"),
                      "evidence_count": pattern.get("evidence_count", 0), "source": "dream"})
    return links


async def _detail_links(request: Request, tenant: str, entity_id: str,
                        rows_by_id: Mapping[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if request.app.state.store is None:
        rows = [row for row in request.app.state.entity_links.values()
                if row["tenant_id"] == tenant and
                (str(row["source_entity_id"]) == entity_id or
                 str(row["target_entity_id"]) == entity_id)]
    else:
        async with request.app.state.store.sessions() as session:
            rows = list((await session.execute(select(entity_links).where(
                entity_links.c.tenant_id == tenant,
                (entity_links.c.source_entity_id == entity_id) |
                (entity_links.c.target_entity_id == entity_id)))).mappings())
    for row in rows:
        source, target = str(_value(row, "source_entity_id")), str(_value(row, "target_entity_id"))
        linked_id = target if source == entity_id else source
        linked = rows_by_id.get(linked_id)
        result.append({"linked_entity_id": linked_id, "linked_entity_name": _entity_name(linked) if linked else linked_id,
                       "link_type": str(_value(row, "link_type") or "related"),
                       "strength": _value(row, "confidence"), "confidence": _value(row, "confidence"),
                       "evidence_count": None, "source": "entity_link"})
    result.extend(_pattern_links(request, tenant, entity_id, rows_by_id))
    return result


def _sort_entity_items(items: list[dict[str, Any]], sort_by: str, descending: bool) -> None:
    key_map: dict[str, Any] = {
        "name": lambda item: item["name"].casefold(), "type": lambda item: item["entity_type"],
        "decisions": lambda item: item["decisions"], "accuracy": lambda item: item["accuracy"] or -1,
        "last": lambda item: item["last_activity"] or "", "id": lambda item: item["id"],
    }
    items.sort(key=key_map.get(sort_by, key_map["name"]), reverse=descending)


@router.get("/entities")
async def dashboard_entities(request: Request, tenant: str = Depends(tenant_id),
                             search: str | None = Query(default=None, max_length=128),
                             limit: int = Query(default=25, ge=1, le=100),
                             cursor: str | None = None,
                             sort_by: Literal["name", "type", "decisions", "accuracy", "last", "id"] = "name",
                             order: Literal["asc", "desc"] = "asc") -> dict[str, Any]:
    rows, decision_rows, finals = await _entity_context(request, tenant)
    rows_by_id = {_entity_id(row): row for row in rows}
    items = [_entity_item(row, _entity_decisions(decision_rows, _entity_id(row)), finals,
                          request.app.state.entity_timeline.get((tenant, UUID(_entity_id(row))), []))
             for row in rows]
    if search:
        needle = search.casefold()
        items = [item for item in items if needle in item["name"].casefold()]
    _sort_entity_items(items, sort_by, order == "desc")
    try:
        offset = max(0, int(cursor or "0"))
    except ValueError:
        raise HTTPException(400, "Invalid entity cursor") from None
    page = items[offset:offset + limit]
    next_cursor = str(offset + limit) if offset + limit < len(items) else None
    return {"items": page, "next_cursor": next_cursor, "limit": limit,
            "total": len(items), "search": search, "sort_by": sort_by, "order": order}


@router.get("/entities/{entity_id}/detail")
async def dashboard_entity_detail(entity_id: UUID, request: Request,
                                  tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    rows, decision_rows, finals = await _entity_context(request, tenant)
    rows_by_id = {_entity_id(row): row for row in rows}
    row = rows_by_id.get(str(entity_id))
    if row is None:
        raise HTTPException(404, "Entity not found")
    scoped = _entity_decisions(decision_rows, str(entity_id))
    timeline = await _entity_timeline_rows(request, tenant, str(entity_id), scoped)
    return {"entity": _entity_item(row, scoped, finals, timeline),
            "factor_importance": _factor_items(request, tenant, row, scoped),
            "timeline": [_timeline_item(item) for item in sorted(timeline, key=lambda value: (_iso(_value(value, "created_at")) or "", str(_value(value, "id"))))],
            "links": await _detail_links(request, tenant, str(entity_id), rows_by_id)}


async def _entity_timeline_rows(request: Request, tenant: str, entity_id: str,
                                decisions_for_entity: Iterable[Any]) -> list[Any]:
    if request.app.state.store is None:
        return _memory_timeline(request, tenant, entity_id, decisions_for_entity)
    async with request.app.state.store.sessions() as session:
        return list((await session.execute(select(entity_timeline).where(
            entity_timeline.c.entity_id == entity_id))).mappings())


@router.get("/entities/{entity_id}/timeline")
async def dashboard_entity_timeline(entity_id: UUID, request: Request,
                                    tenant: str = Depends(tenant_id),
                                    limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    rows, decision_rows, finals = await _entity_context(request, tenant)
    if str(entity_id) not in {_entity_id(row) for row in rows}:
        raise HTTPException(404, "Entity not found")
    timeline = await _entity_timeline_rows(request, tenant, str(entity_id),
                                           _entity_decisions(decision_rows, str(entity_id)))
    ordered = sorted(timeline, key=lambda value: (_iso(_value(value, "created_at")) or "", str(_value(value, "id"))))
    return {"entity_id": str(entity_id), "items": [_timeline_item(item) for item in ordered[:limit]],
            "limit": limit, "total": len(ordered)}


@router.get("/request-log")
async def dashboard_request_log(request: Request, tenant: str = Depends(tenant_id),
                               limit: int = Query(default=50, ge=1, le=500),
                               filter: Literal["score", "verify", "entity", "connector"] | None = None) -> dict[str, Any]:
    buffer = getattr(request.app.state, "request_log", None)
    entries = buffer.recent(tenant) if isinstance(buffer, RequestLogBuffer) else []
    if filter is not None:
        terms = {"score": ("/score",), "verify": ("/verify",),
                 "entity": ("/entity", "/entities"), "connector": ("/connector",)}
        entries = [entry for entry in entries if any(term in entry.path.casefold() for term in terms[filter])]
    items = [entry.as_dict() for entry in entries[:limit]]
    return {"items": items, "limit": limit, "count": len(items), "filter": filter}


def _dashboard_worker(request: Request, tenant: str, provider: str) -> Any:
    if provider not in CONNECTOR_REGISTRY:
        raise HTTPException(404, "Connector not found")
    from jm_hosted.routers.connectors import _worker
    return _worker(request, tenant, provider)


def _connector_label(provider: str) -> str:
    return {"hubspot": "HubSpot", "google_calendar": "Google Calendar", "slack": "Slack"}.get(
        provider, provider.replace("_", " ").title())


def _connector_item(request: Request, tenant: str, provider: str) -> dict[str, Any]:
    worker = _dashboard_worker(request, tenant, provider)
    health = worker.health()
    sync_key = f"{tenant}:{provider}"
    event_count = health.get("worker_processed", health.get("message_count", 0))
    last_sync = health.get("last_synced_at") or health.get("last_poll_at")
    return {
        "name": provider,
        "label": _connector_label(provider),
        "status": str(health.get("status", "idle")).lower(),
        "mode": str(health.get("mode", "mock")),
        "last_sync": last_sync,
        "event_count": int(event_count or 0),
        "error_count": int(health.get("worker_errors", health.get("error_count", 0)) or 0),
        "last_error": health.get("last_error"),
        "syncing": sync_key in getattr(request.app.state, "dashboard_connector_syncing", set()),
        "health": health,
    }


@router.get("/connectors")
async def dashboard_connectors(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    items = [_connector_item(request, tenant, provider) for provider in CONNECTOR_REGISTRY]
    return {"tenant_id": tenant, "items": items, "count": len(items)}


@router.post("/connectors/{provider}/sync")
async def dashboard_connector_sync(provider: str, request: Request,
                                   tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    worker = _dashboard_worker(request, tenant, provider)
    from jm_hosted.routers.connectors import sync_worker
    await sync_worker(request, tenant, provider, worker)
    return {"tenant_id": tenant, "connector": _connector_item(request, tenant, provider),
            "processed": worker.stats.processed, "errors": worker.stats.errors}


def _dashboard_scheduler(request: Request, tenant: str) -> Any:
    from jm_hosted.routers.connectors import _dream_scheduler, _feed_dream_scheduler
    scheduler = _dream_scheduler(request, tenant)
    _feed_dream_scheduler(request, tenant, scheduler)
    return scheduler


@router.get("/dream")
async def dashboard_dream_status(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    scheduler = _dashboard_scheduler(request, tenant)
    return cast(dict[str, Any], scheduler.status())


@router.post("/dream/trigger")
async def dashboard_dream_trigger(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    scheduler = _dashboard_scheduler(request, tenant)
    from jm_hosted.routers.connectors import trigger_scheduler
    return await trigger_scheduler(request, tenant, scheduler)


def _feedback_items(request: Request, tenant: str) -> list[dict[str, Any]]:
    resolutions = getattr(request.app.state, "dashboard_feedback_resolutions", {})
    engine = request.app.state.feedback_engine
    items: list[dict[str, Any]] = []
    for (owner, space_id), stored_events in getattr(engine, "_events", {}).items():
        if owner != tenant:
            continue
        for stored in stored_events:
            event = stored.event
            event_id = str(event.event_id)
            if stored.applied or (tenant, event_id) in resolutions:
                continue
            context = dict(event.context or {})
            items.append({
                "id": event_id,
                "event_id": event_id,
                "receipt_id": str(event.receipt_id),
                "space_id": str(space_id),
                "category": context.get("category"),
                "score": context.get("score"),
                "confidence": context.get("confidence"),
                "action": context.get("scored_action") or event.rejected_action,
                "preferred_action": event.preferred_action,
                "feedback_type": event.feedback_type,
                "created_at": _iso(event.created_at),
                "status": "pending",
            })
    return sorted(items, key=lambda item: item["created_at"] or "", reverse=True)


async def _db_feedback_items(request: Request, tenant: str) -> list[dict[str, Any]]:
    async with request.app.state.store.sessions() as session:
        rows = list((await session.execute(select(feedback_events).where(
            feedback_events.c.tenant_id == tenant, feedback_events.c.applied.is_(False)).order_by(
                feedback_events.c.created_at.desc(), feedback_events.c.id.desc()))).mappings())
    items: list[dict[str, Any]] = []
    for row in rows:
        try:
            context = open_sealed(row["context"], tenant, f"feedback.context:{row['id']}")
        except (TypeError, ValueError, KeyError):
            continue
        disposition = context.get("dashboard_disposition")
        if disposition in {"confirm", "override", "skip"}:
            continue
        items.append({
            "id": str(row["id"]), "event_id": str(row["id"]), "receipt_id": str(row["receipt_id"]),
            "space_id": str(row["space_id"]), "category": context.get("category"),
            "score": context.get("score"), "confidence": context.get("confidence"),
            "action": context.get("scored_action") or row["rejected_action"],
            "preferred_action": row["preferred_action"], "feedback_type": row["feedback_type"],
            "created_at": row["created_at"].isoformat() if row["created_at"] else None,
            "status": "pending",
        })
    return items


@router.get("/feedback-queue")
async def dashboard_feedback_queue(request: Request, tenant: str = Depends(tenant_id),
                                   limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    items = (await _db_feedback_items(request, tenant) if request.app.state.store is not None
             else _feedback_items(request, tenant))[:limit]
    return {"tenant_id": tenant, "items": items, "count": len(items), "limit": limit}


@router.post("/feedback/{feedback_id}/resolve")
async def dashboard_feedback_resolve(feedback_id: UUID, payload: FeedbackResolution, request: Request,
                                     tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner", "verifier"})
    if request.app.state.store is not None:
        async with request.app.state.store.space_write(tenant) as session:
            row = (await session.execute(select(feedback_events).where(
                feedback_events.c.id == str(feedback_id), feedback_events.c.tenant_id == tenant,
                feedback_events.c.applied.is_(False)).with_for_update())).mappings().first()
            if row is None:
                raise HTTPException(404, "Feedback item not found")
            try:
                context = open_sealed(row["context"], tenant, f"feedback.context:{row['id']}")
            except (TypeError, ValueError, KeyError):
                raise HTTPException(409, "Feedback context unavailable") from None
            if context.get("dashboard_disposition") in {"confirm", "override", "skip"}:
                raise HTTPException(404, "Feedback item not found")
            context.update({"dashboard_disposition": payload.action,
                            "dashboard_resolved_at": _now().isoformat()})
            await session.execute(update(feedback_events).where(
                feedback_events.c.id == str(feedback_id), feedback_events.c.applied.is_(False)).values(
                    context=seal(context, tenant, f"feedback.context:{row['id']}")))
        return {"tenant_id": tenant, "id": str(feedback_id), "status": payload.action}
    pending = {item["id"] for item in _feedback_items(request, tenant)}
    if str(feedback_id) not in pending:
        raise HTTPException(404, "Feedback item not found")
    resolutions = getattr(request.app.state, "dashboard_feedback_resolutions", {})
    request.app.state.dashboard_feedback_resolutions = resolutions
    resolutions[(tenant, str(feedback_id))] = payload.action
    return {"tenant_id": tenant, "id": str(feedback_id), "status": payload.action}


def _merge_items(request: Request, tenant: str) -> list[dict[str, Any]]:
    resolutions = getattr(request.app.state, "dashboard_merge_resolutions", {})
    items: list[dict[str, Any]] = []
    for provider in CONNECTOR_REGISTRY:
        worker = _dashboard_worker(request, tenant, provider)
        entities = worker.resolver.entities
        for candidate in worker.resolver.pending_candidates():
            candidate_id = str(candidate.candidate_id)
            if (tenant, candidate_id) in resolutions:
                continue
            left = entities.get(str(candidate.new_entity_id or candidate.source_id), {})
            right = entities.get(str(candidate.candidate_entity_id), {})
            items.append({
                "id": candidate_id,
                "candidate_id": candidate_id,
                "entity_a": {"id": str(left.get("id", candidate.new_entity_id or candidate.source_id)),
                              "name": str(left.get("display_name", candidate.source_id))},
                "entity_b": {"id": str(right.get("id", candidate.candidate_entity_id)),
                              "name": str(right.get("display_name", candidate.candidate_entity_id))},
                "confidence": candidate.confidence,
                "source": provider,
                "match_method": candidate.match_method,
                "status": "pending",
            })
    return items


@router.get("/merge-candidates")
async def dashboard_merge_candidates(request: Request, tenant: str = Depends(tenant_id),
                                     limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    items = _merge_items(request, tenant)
    if request.app.state.store is not None and items:
        candidate_ids = [item["candidate_id"] for item in items]
        async with request.app.state.store.sessions() as session:
            rows = (await session.execute(select(entity_links.c.metadata).where(
                entity_links.c.tenant_id == tenant,
                entity_links.c.link_type.in_(("resolution_merge", "resolution_reject", "resolution_defer"))
            ))).all()
        resolved = {str((row[0] or {}).get("candidate_id")) for row in rows
                    if isinstance(row[0], dict) and (row[0] or {}).get("candidate_id") in candidate_ids}
        items = [item for item in items if item["candidate_id"] not in resolved]
    items = items[:limit]
    return {"tenant_id": tenant, "items": items, "count": len(items), "limit": limit}


@router.post("/merge/{candidate_id}/resolve")
async def dashboard_merge_resolve(candidate_id: str, payload: MergeResolution, request: Request,
                                  tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    from jm_hosted.connectors.resolution import ResolutionCandidate
    target_worker: Any = None
    candidate: ResolutionCandidate | None = None
    for provider in CONNECTOR_REGISTRY:
        worker = _dashboard_worker(request, tenant, provider)
        match = next((item for item in worker.resolver.pending_candidates()
                      if str(item.candidate_id) == candidate_id), None)
        if match is not None:
            target_worker, candidate = worker, match
            break
    if target_worker is None or candidate is None:
        raise HTTPException(404, "Merge candidate not found")
    resolutions = getattr(request.app.state, "dashboard_merge_resolutions", {})
    request.app.state.dashboard_merge_resolutions = resolutions
    if payload.action == "defer":
        result = {"candidate_id": candidate_id, "status": "deferred"}
    else:
        try:
            result = (target_worker.resolver.accept_candidate(candidate_id) if payload.action == "merge"
                      else target_worker.resolver.reject_candidate(candidate_id))
        except (KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
    source_id = str(candidate.new_entity_id or candidate.source_id)
    target_id = str(candidate.candidate_entity_id)
    link = {"id": uuid4(), "tenant_id": tenant, "source_entity_id": source_id,
            "target_entity_id": target_id, "link_type": f"resolution_{payload.action}",
            "confidence": candidate.confidence,
            "metadata": {"source": "dashboard", "candidate_id": candidate_id},
            "created_at": _now()}
    if request.app.state.store is None:
        request.app.state.entity_links[link["id"]] = link
    if payload.action == "merge":
        target_worker.store.add_link(link)
    if request.app.state.store is not None:
        async with request.app.state.store.space_write(tenant) as session:
            existing_entities = set((await session.scalars(select(entity_table.c.id).where(
                entity_table.c.tenant_id == tenant, entity_table.c.id.in_((source_id, target_id))))).all())
            if {source_id, target_id}.issubset({str(value) for value in existing_entities}):
                await session.execute(insert(entity_links).values(
                    id=str(link["id"]), tenant_id=tenant, source_entity_id=source_id,
                    target_entity_id=target_id, link_type=link["link_type"],
                    confidence=link["confidence"], metadata=link["metadata"], created_at=link["created_at"]))
    if payload.action != "merge":
        result["status"] = "rejected" if payload.action == "reject" else "deferred"
    current_entities = {str(entity["id"]): entity for entity in target_worker.resolver.iter_entities()}
    for entity_id in list(target_worker.store.entities):
        if entity_id not in current_entities:
            target_worker.store.entities.pop(entity_id, None)
    for entity in current_entities.values():
        target_worker.store.upsert(entity)
    resolutions[(tenant, candidate_id)] = payload.action
    return {"tenant_id": tenant, "candidate_id": candidate_id, **result,
            "status": {"merge": "merged", "reject": "rejected", "defer": "deferred"}[payload.action]}


__all__ = ["router"]
