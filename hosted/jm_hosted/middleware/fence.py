"""Fail-closed admission checks for active subject erasure barriers."""
from __future__ import annotations

import json
from typing import Any
from uuid import UUID
from jm_hosted._typing import Request
from fastapi.responses import JSONResponse
from sqlalchemy import text


async def check(request: Request) -> JSONResponse | None:
    import sys
    print(f"FENCE_CHECK path={request.url.path}", file=sys.stderr, flush=True)
    store = getattr(request.app.state, "store", None)
    tenant = getattr(request.state, "tenant_id", None)
    if store is None:
        if tenant is None:
            return None
        path = request.scope.get("path", "")
        if request.method == "DELETE" and "/entities/" in path:
            return None
        if path.endswith("/score") or path.endswith("/verify"):
            body = await request.body()
            async def receive_memory() -> dict[str, Any]:
                return {"type": "http.request", "body": body, "more_body": False}
            request._receive = receive_memory  # type: ignore[method-assign]
            try:
                value = json.loads(body or b"{}")
                entity = UUID(value["entity_id"]) if value.get("entity_id") else None
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                entity = None
            if entity is not None and (tenant, entity) in getattr(request.app.state, "retired_entity_keys", set()):
                return JSONResponse({"detail": "Entity is fenced for erasure"}, status_code=410)
            return None
        if "/entities/" in path:
            try:
                entity = UUID(path.split("/entities/", 1)[1].split("/", 1)[0])
            except ValueError:
                return None
            if (tenant, entity) in getattr(request.app.state, "retired_entity_keys", set()):
                return JSONResponse({"detail": "Entity is fenced for erasure"}, status_code=410)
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
        body = await request.body()
        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}
        request._receive = receive  # type: ignore[method-assign]
        try:
            value = json.loads(body or b"{}")
            entity_id = str(UUID(value["entity_id"])) if value.get("entity_id") else None
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            entity_id = None
    space_id = path.split("/spaces/", 1)[1].split("/", 1)[0] if "/spaces/" in path else None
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
    if hit:
        return JSONResponse({"detail": "Entity is fenced for erasure"}, status_code=410)
    return None
