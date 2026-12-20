"""Tenant-scoped regime events and qualification controls."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from jm_hosted._typing import Request
from sqlalchemy import String, column, insert, select, table, update

from jm_hosted.db.models import uuid_type, json_type, timestamp
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.models import Wire

router = APIRouter()
PAGE_MAX = 100

_regime_meta = table(
    "regime_events", column("id", uuid_type), column("tenant_id", uuid_type), column("space_id", uuid_type),
    column("detected_at", timestamp), column("regime_type", String), column("severity", String),
    column("evidence", json_type), column("resolved_at", timestamp), column("resolution", String),
    column("category", String))


class RegimeResolutionIn(Wire):
    resolution: Literal["adapted", "reverted", "acknowledged"]


async def _space(request: Request, tenant: str, space_id: UUID) -> None:
    if request.app.state.store is None:
        if (tenant, space_id) not in request.app.state.spaces:
            raise HTTPException(404, "Space not found")
    elif await request.app.state.store.space(tenant, str(space_id)) is None:
        raise HTTPException(404, "Space not found")


async def _persist_event(request: Request, event: dict[str, Any]) -> None:
    if request.app.state.store is None:
        return
    async with request.app.state.store.sessions.begin() as session:
        await session.execute(insert(_regime_meta).values(
            id=str(event["id"]), tenant_id=event["tenant_id"], space_id=str(event["space_id"]),
            detected_at=event["detected_at"], regime_type=event["regime_type"], severity=event["severity"],
            evidence=event["evidence"], category=event.get("category")))


@router.get("/spaces/{space_id}/regimes")
async def list_regimes(space_id: UUID, request: Request, limit: int = Query(default=50, ge=1, le=PAGE_MAX),
                       tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    await _space(request, tenant, space_id)
    if request.app.state.store is None:
        items = request.app.state.regime_detector.events(tenant, space_id)
        return {"items": items[:limit], "next_cursor": None}
    async with request.app.state.store.sessions() as session:
        rows = list((await session.execute(select(_regime_meta).where(
            _regime_meta.c.tenant_id == tenant, _regime_meta.c.space_id == str(space_id)).order_by(
                _regime_meta.c.detected_at.desc(), _regime_meta.c.id.desc()).limit(limit))).mappings())
    return {"items": [dict(row) for row in rows], "next_cursor": None}


@router.get("/spaces/{space_id}/regimes/{regime_id}")
async def get_regime(space_id: UUID, regime_id: UUID, request: Request,
                     tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    await _space(request, tenant, space_id)
    if request.app.state.store is None:
        event = next((row for row in request.app.state.regime_detector.events(tenant, space_id)
                      if row["id"] == regime_id), None)
    else:
        async with request.app.state.store.sessions() as session:
            event = (await session.execute(select(_regime_meta).where(
                _regime_meta.c.id == str(regime_id), _regime_meta.c.tenant_id == tenant,
                _regime_meta.c.space_id == str(space_id)))).mappings().first()
            event = dict(event) if event is not None else None
    if event is None:
        raise HTTPException(404, "Regime event not found")
    return dict(event)


@router.post("/spaces/{space_id}/regimes/{regime_id}/resolve")
async def resolve_regime(space_id: UUID, regime_id: UUID, payload: RegimeResolutionIn, request: Request,
                         tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    await _space(request, tenant, space_id)
    if request.app.state.store is None:
        event = request.app.state.regime_detector.resolve(tenant, space_id, regime_id, payload.resolution)
        if event is None:
            raise HTTPException(404, "Regime event not found")
        return cast(dict[str, Any], event)
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    async with request.app.state.store.sessions.begin() as session:
        result = await session.execute(update(_regime_meta).where(
            _regime_meta.c.id == str(regime_id), _regime_meta.c.tenant_id == tenant,
            _regime_meta.c.space_id == str(space_id)).values(
                resolution=payload.resolution, resolved_at=now).returning(_regime_meta))
        row = result.mappings().first()
    if row is None:
        raise HTTPException(404, "Regime event not found")
    return dict(row)


@router.get("/spaces/{space_id}/qualification")
async def qualification_status(space_id: UUID, request: Request,
                               tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    await _space(request, tenant, space_id)
    return cast(dict[str, Any], request.app.state.qualification_engine.status(tenant, space_id))


@router.get("/spaces/{space_id}/qualification/status")
async def qualification_status_alias(space_id: UUID, request: Request,
                                     tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    return await qualification_status(space_id, request, tenant)
