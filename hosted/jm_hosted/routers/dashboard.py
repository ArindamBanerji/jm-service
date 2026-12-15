"""Tenant-scoped aggregation endpoints for the JM management dashboard."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select

from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions, observations, spaces
from jm_hosted.models import Space, SpaceCreate
from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.oracle import Decision

router = APIRouter()


def _now() -> datetime:
    return datetime.now(timezone.utc)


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
    return row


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


def _category_rows(request: Request, tenant: str, space: Any, rows: list[Decision],
                   finals: Mapping[UUID, str]) -> list[dict[str, Any]]:
    config = _space_config(space)
    output: list[dict[str, Any]] = []
    for category in config.categories:
        scoped = [decision for decision in rows if decision.category == category]
        confirmed, verified = _category_accuracy(scoped, finals)
        gate = _gate_for(request, tenant, space, category, rows, finals)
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
        observation_rows = list((await session.execute(select(observations).where(
            observations.c.receipt_id.in_([row["receipt_id"] for row in decision_rows])))).mappings()) if decision_rows else []
    converted: list[Decision] = []
    for row in decision_rows:
        factors = row.get("factors") or []
        converted.append(Decision(tenant=tenant, space_id=UUID(str(row["space_id"])), receipt_id=UUID(str(row["receipt_id"])),
                                 reference_id=str(row["reference_id"]), scored_at=row["scored_at"], category=str(row["category"]),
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
                       "theta_min": gate.theta, "gate_status": gate.status})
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


@router.get("/overview")
async def overview(request: Request, tenant: str = Depends(tenant_id), space_id: UUID | None = None) -> dict[str, Any]:
    space, rows, finals = await _context(request, tenant, space_id)
    categories = _category_rows(request, tenant, space, rows, finals)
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
    items = _category_rows(request, tenant, space, rows, finals)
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


__all__ = ["router"]
