"""Feature entry points shared by the hosted and combined applications."""
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from sqlalchemy import select

from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.conservation import actor_api
from jm_hosted.conservation.partitions import registry
from jm_hosted.db.models import audit_operations
from jm_hosted.entities.contracts import EntityCreate, EntityResponse
from jm_hosted.routers import accuracy_history, admin, dashboard, entity_dream, events, feedback, judgment, ledger, regime, spaces, transfer
from jm_hosted.routers.entities import create_entity
from jm_hosted.scoring.counterfactual import DEFAULT_POLICY

router = APIRouter()
SPACE = "/spaces/{space_id}"

# Register the actual handlers so FastAPI retains their dependencies and input validation.
router.add_api_route(SPACE + "/capital", judgment.judgment_capital, methods=["GET"])
router.add_api_route(SPACE + "/transfer", transfer.history, methods=["GET"], dependencies=[Depends(gated("transfer"))])
router.add_api_route(SPACE + "/dashboard", dashboard.overview, methods=["GET"])
router.add_api_route(SPACE + "/accuracy-history", accuracy_history.accuracy_history, methods=["GET"])
router.add_api_route(SPACE + "/dashboard/overview", dashboard.overview, methods=["GET"])
router.add_api_route(SPACE + "/dashboard/accuracy-by-category", dashboard.accuracy_by_category, methods=["GET"])
router.add_api_route(SPACE + "/dashboard/recent-decisions", dashboard.recent_decisions, methods=["GET"])
router.add_api_route(SPACE + "/dashboard/gate-timeline", dashboard.gate_timeline, methods=["GET"])
router.add_api_route(SPACE + "/dashboard/timeline", dashboard.gate_timeline, methods=["GET"])
router.add_api_route(SPACE + "/dream/status", entity_dream.list_runs, methods=["GET"])
router.add_api_route(SPACE + "/feedback", feedback.feedback_stats, methods=["GET"])
router.add_api_route(SPACE + "/audit", ledger.ledger, methods=["GET"])
router.add_api_route("/connectors", dashboard.dashboard_connectors, methods=["GET"])
router.add_api_route("/agents", actor_api.register, methods=["POST"], status_code=201)


@router.get("/agents")
async def agents(request: Request, limit: int = Query(50, ge=1, le=100),
                 after: UUID | None = None) -> dict[str, Any]:
    tenant = actor_api.context(request)
    require_role(request, {"owner"})
    query = select(registry).where(registry.c.tenant_id == tenant, registry.c.status != "retired")
    if after is not None:
        query = query.where(registry.c.agent_id > str(after))
    async with admin._store(request).sessions() as session:
        items = (await session.execute(query.order_by(registry.c.agent_id).limit(limit + 1))).mappings().all()
    return {"items": [dict(row) for row in items[:limit]],
            "next_cursor": str(items[limit - 1]["agent_id"]) if len(items) > limit else None}


@router.get("/qualification")
async def qualification(request: Request, tenant: str = Depends(tenant_id), limit: int = 50,
                        cursor: UUID | None = None) -> dict[str, Any]:
    page = await spaces.list_spaces(request, tenant, limit, cursor)
    engine = request.app.state.qualification_engine
    items = [{"space_id": space.id, "qualification": engine.status(tenant, space.id)} for space in page.items]
    return {"items": items, "next_cursor": page.next_cursor}


@router.get("/audit")
async def audit(request: Request, tenant: str = Depends(tenant_id), after: int = Query(0, ge=0),
                limit: int = Query(50, ge=1, le=100)) -> dict[str, Any]:
    require_role(request, {"owner"})
    async with admin._store(request).sessions() as session:
        rows = (await session.execute(select(audit_operations).where(
            audit_operations.c.tenant_id == tenant, audit_operations.c.seq > after
        ).order_by(audit_operations.c.seq).limit(limit + 1))).mappings().all()
    return {"items": [dict(row) for row in rows[:limit]],
            "next_cursor": rows[limit - 1]["seq"] if len(rows) > limit else None}


@router.get("/ip-allowlist")
async def ip_allowlist(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    admin._store(request)
    return await admin.get_ip_allowlist(UUID(tenant), request)


@router.get(SPACE + "/counterfactual")
async def policy_defaults(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    await regime._space(request, tenant, space_id)
    return {"space_id": space_id, "policy": DEFAULT_POLICY}


@router.post(SPACE + "/events", status_code=202)
async def space_event(space_id: UUID, request: Request, payload: dict[str, Any] = Body(...),
                      idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
                      tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    await regime._space(request, tenant, space_id)
    if "space_id" in payload and payload["space_id"] != str(space_id):
        raise HTTPException(422, "Event space_id must match the URL")
    return await events.receive_event(request, {**payload, "space_id": str(space_id)}, idempotency_key, tenant)


@router.post(SPACE + "/entities", status_code=201)
async def space_entity(space_id: UUID, payload: EntityCreate, request: Request,
                       tenant: str = Depends(tenant_id)) -> EntityResponse:
    await regime._space(request, tenant, space_id)
    if payload.space_id is not None and payload.space_id != space_id:
        raise HTTPException(422, "Entity space_id must match the URL")
    return await create_entity(payload.model_copy(update={"space_id": space_id}), request, tenant)
