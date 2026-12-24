"""Tenant-scoped generic webhook ingestion and schema mappings."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
from threading import RLock
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from jm_hosted.middleware.errors import RateLimited
from jm_hosted._typing import Request

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.events import DEFAULT_MAPPING, EventNormalizer, inbox

router = APIRouter()
_MAX_EVENT_BYTES = 256 * 1024
_IDEMPOTENCY_WINDOW = timedelta(hours=24)
_RATE_LIMITS = {"free": 10, "starter": 100, "pro": 1000, "business": 5000, "enterprise": 5000}


def _state(request: Request, name: str, factory: Any) -> Any:
    value = getattr(request.app.state, name, None)
    if value is None:
        value = factory()
        setattr(request.app.state, name, value)
    return value


def _mapping(request: Request, tenant: str) -> tuple[str, dict[str, Any]]:
    mappings: dict[str, dict[str, Any]] = _state(request, "event_mappings", dict)
    saved = mappings.get(tenant)
    if saved is None:
        return "default", dict(DEFAULT_MAPPING)
    return str(saved["mapping_id"]), dict(saved["mapping"])


def _prune_idempotency(request: Request, now: datetime) -> dict[tuple[str, str], tuple[datetime, bytes, dict[str, Any]]]:
    records: dict[tuple[str, str], tuple[datetime, bytes, dict[str, Any]]] = _state(
        request, "event_idempotency", dict,
    )
    for key, (created, _, _) in list(records.items()):
        if now - created >= _IDEMPOTENCY_WINDOW:
            records.pop(key, None)
    return records


def _enforce_rate_limit(request: Request, tenant: str, now: datetime) -> None:
    if getattr(request.state, "rate_limit_exempt", False):
        return
    windows: dict[str, deque[datetime]] = _state(request, "event_rate_windows", dict)
    queue = windows.setdefault(tenant, deque())
    while queue and now - queue[0] >= timedelta(minutes=1):
        queue.popleft()
    plan = str(getattr(request.state, "plan", "free")).lower()
    limit = _RATE_LIMITS.get(plan, _RATE_LIMITS["free"])
    if len(queue) >= limit:
        raise RateLimited("Event rate limit exceeded")
    queue.append(now)


def _queue_for_dream(request: Request, tenant: str, event: dict[str, Any]) -> None:
    # Import lazily: connectors owns the scheduler factory and imports the
    # provider connectors used by the rest of the router.
    from jm_hosted.routers.connectors import _dream_scheduler

    _dream_scheduler(request, tenant).enqueue([event])


@router.post("/events", status_code=202)
async def receive_event(
    request: Request,
    payload: Any = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: str = Depends(tenant_id),
) -> dict[str, Any]:
    """Normalize one source event and enqueue it for the Dream pipeline."""
    if getattr(request.state, "zdr", False) or tenant in request.app.state.zdr_tenants:
        raise HTTPException(403, "Event ingestion is unavailable for zero-data-retention tenants")
    if not isinstance(payload, dict):
        raise HTTPException(422, "Event payload must be a JSON object")
    try:
        encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False,
                             sort_keys=True, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError) as exc:
        raise HTTPException(422, "Event payload must contain JSON values") from exc
    if len(encoded) > _MAX_EVENT_BYTES:
        raise HTTPException(413, "Event payload exceeds 256KB")
    if idempotency_key is not None and not 1 <= len(idempotency_key) <= 128:
        raise HTTPException(422, "Idempotency-Key must contain 1 to 128 characters")

    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    digest = hashlib.sha256(encoded).digest()
    if request.app.state.store is not None:
        async with request.app.state.store.space_write(tenant, exclusive=True) as session:
            response, request.state.replay = await inbox.receive(
                session, tenant, payload, idempotency_key, digest, now,
                None if getattr(request.state, "rate_limit_exempt", False) else
                _RATE_LIMITS.get(str(getattr(request.state, "plan", "free")).lower(), _RATE_LIMITS["free"]))
        return response
    lock: RLock = _state(request, "event_lock", RLock)
    with lock:
        idempotency = _prune_idempotency(request, now)
        if idempotency_key is not None:
            saved = idempotency.get((tenant, idempotency_key))
            if saved is not None:
                if saved[1] != digest:
                    raise HTTPException(409, "Idempotency-Key already used for a different event")
                request.state.replay = True
                return dict(saved[2])
        _enforce_rate_limit(request, tenant, now)
        _, mapping = _mapping(request, tenant)
        response = inbox.normalize(payload, mapping)
        normalized = response["normalized_shape"]
        _queue_for_dream(request, tenant, normalized)
        records: dict[str, list[dict[str, Any]]] = _state(request, "events", dict)
        records.setdefault(tenant, []).append({
            "received_at": now,
            "event_type": normalized["event_type"],
        })
        if idempotency_key is not None:
            idempotency[(tenant, idempotency_key)] = (now, digest, dict(response))
        return response


@router.put("/events/mapping")
async def put_mapping(
    request: Request,
    body: dict[str, Any] = Body(...),
    tenant: str = Depends(tenant_id),
) -> dict[str, Any]:
    """Store a tenant's JSONPath mapping, optionally checking a sample."""
    require_role(request, {"owner"})
    candidate = body.get("mapping")
    if candidate is None:
        candidate = {key: value for key, value in body.items() if key != "sample"}
    if not isinstance(candidate, dict):
        raise HTTPException(422, "mapping must be an object")
    sample = body.get("sample")
    if sample is not None and not isinstance(sample, dict):
        raise HTTPException(422, "sample must be an object")
    try:
        validated, warnings = EventNormalizer.validate_mapping(candidate, sample)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    mapping_id = str(uuid4())
    value = {"mapping_id": mapping_id, "mapping": dict(candidate)}
    if request.app.state.store is not None:
        async with request.app.state.store.space_write(tenant, exclusive=True) as session:
            await inbox.save_config(session, tenant, await inbox.config(session, tenant), value)
    else:
        mappings: dict[str, dict[str, Any]] = _state(request, "event_mappings", dict)
        mappings[tenant] = value
    return {"mapping_id": mapping_id, "validated_fields": validated, "warnings": warnings}


@router.get("/events/mapping")
async def get_mapping(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    if request.app.state.store is not None:
        async with request.app.state.store.sessions() as session:
            row = await inbox.config(session, tenant)
            if row and row["config"]:
                return dict(row["config"])
        return {"mapping_id": "default", "mapping": dict(DEFAULT_MAPPING)}
    mapping_id, mapping = _mapping(request, tenant)
    return {"mapping_id": mapping_id, "mapping": mapping}


@router.get("/events/stats")
async def event_stats(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    if request.app.state.store is not None:
        async with request.app.state.store.sessions() as session:
            return await inbox.stats(session, tenant, datetime.now(timezone.utc))  # TIMING-SAFE: server-owned UTC timestamp
    records: dict[str, list[dict[str, Any]]] = _state(request, "events", dict)
    with _state(request, "event_lock", RLock):
        rows = list(records.get(tenant, []))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)  # TIMING-SAFE: server-owned UTC timestamp
    recent = [row for row in rows if row["received_at"] >= cutoff]
    by_type: dict[str, int] = {}
    for row in rows:
        event_type = str(row["event_type"])
        by_type[event_type] = by_type.get(event_type, 0) + 1
    last = max(rows, key=lambda row: row["received_at"]) if rows else None
    return {
        "total_received": len(rows),
        "last_24h": len(recent),
        "by_type_counts": by_type,
        "last_event_at": last["received_at"].isoformat() if last else None,
    }


__all__ = ["router"]
