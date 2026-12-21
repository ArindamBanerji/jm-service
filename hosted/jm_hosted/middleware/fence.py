"""Fail-closed admission checks for active subject erasure barriers."""
from __future__ import annotations

import json
from jm_hosted.middleware.body import BodyReader
from uuid import UUID
from jm_hosted._typing import Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from jm_hosted.score_trace import trace


async def _body_entity(request: Request) -> UUID | None:
    trace("FENCE before=body")
    body = await BodyReader.read(request)
    trace(f"FENCE after=body bytes={len(body)}")
    try:
        value = json.loads(body)
        if isinstance(value, dict) and isinstance(value.get("entity_id"), str):
            return UUID(value["entity_id"])
    except (ValueError, RecursionError):
        pass
    return None


async def check(request: Request) -> JSONResponse | None:
    result = await _check(request)
    trace(f"FENCE return={result.status_code if result is not None else None}")
    return result


async def _check(request: Request) -> JSONResponse | None:
    store = getattr(request.app.state, "store", None)
    tenant = getattr(request.state, "tenant_id", None)
    if store is None:
        if tenant is None:
            return None
        path = request.scope.get("path", "")
        if request.method == "DELETE" and "/entities/" in path:
            return None
        if path.endswith("/score") or path.endswith("/verify"):
            entity = await _body_entity(request)
            if entity is not None and (tenant, entity) in getattr(request.app.state, "retired_entity_keys", set()):
                return JSONResponse({"stage": "fence", "error": "erasure_fence", "detail": "Entity is fenced for erasure"}, status_code=410)
            return None
        if "/entities/" in path:
            try:
                entity = UUID(path.split("/entities/", 1)[1].split("/", 1)[0])
            except ValueError:
                return None
            if (tenant, entity) in getattr(request.app.state, "retired_entity_keys", set()):
                return JSONResponse({"stage": "fence", "error": "erasure_fence", "detail": "Entity is fenced for erasure"}, status_code=410)
        return None
    if tenant is None:
        return None
    path = request.scope.get("path", "")
    if request.method == "DELETE" and "/entities/" in path:
        return None
    if request.scope.get("root_path") and path.startswith(request.scope["root_path"] + "/"):
        path = path[len(request.scope["root_path"]):]
    entity_id: str | None = None
    if "/entities/" in path:
        candidate = path.split("/entities/", 1)[1].split("/", 1)[0]
        try:
            entity_id = str(UUID(candidate))
        except ValueError:
            entity_id = None
    elif path.endswith("/score") or path.endswith("/verify"):
        subject = await _body_entity(request)
        entity_id = str(subject) if subject is not None else None
    space_id = path.split("/spaces/", 1)[1].split("/", 1)[0] if "/spaces/" in path else None
    if space_id == "route" and path.endswith("/spaces/route"):
        space_id = None
    if space_id:
        try:
            space_id = str(UUID(space_id))
        except ValueError:
            return JSONResponse({"stage": "fence", "error": "invalid_space_id", "detail": "Invalid space ID"}, status_code=422)
    trace("FENCE before=session")
    async with store.sessions() as session:
        # entity_erasure_barriers is provisioned by Alembic; never run DDL in
        # the score/verify request path because PostgreSQL schema locks block it.
        if entity_id is not None:
            hit = await session.scalar(text(
                "SELECT 1 FROM entity_erasure_barriers b JOIN entities e ON e.space_id=b.space_id "
                "WHERE e.tenant_id=:tenant AND e.id=:entity AND b.entity_id=:entity"),
                {"tenant": tenant, "entity": entity_id})
        elif space_id:
            hit = await session.scalar(text(
                "SELECT 1 FROM entity_erasure_barriers b JOIN spaces s ON s.id=b.space_id "
                "WHERE s.tenant_id=:tenant AND b.space_id=:space"), {"tenant": tenant, "space": space_id})
        else:
            hit = None
    trace("FENCE after=session")
    if hit:
        return JSONResponse({"stage": "fence", "error": "erasure_fence", "detail": "Entity is fenced for erasure"}, status_code=410)
    return None
