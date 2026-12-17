"""Optional HTTP surface for the V3 agent registry.

The serial join mounts this router and supplies an authenticated
AgentRegistry instance on app.state.agent_registry.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query
from jm_hosted._typing import Request
from pydantic import BaseModel, ConfigDict, Field

from jm_hosted.agents.models import AgentCreate, AgentPatch
from jm_hosted.agents.storage import AgentError, AgentPermissionError

router = APIRouter()


class AgentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)
    allowed_entity_types: tuple[str, ...] = ()
    allowed_categories: tuple[str, ...] = ()
    read_fields: tuple[str, ...] = ()
    gate_overrides: dict[str, int] = Field(default_factory=dict)


class AgentPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    status: str | None = None
    allowed_entity_types: tuple[str, ...] | None = None
    allowed_categories: tuple[str, ...] | None = None
    read_fields: tuple[str, ...] | None = None
    gate_overrides: dict[str, int] | None = None


class CredentialBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key_id: str = Field(min_length=1, max_length=128)
    role: str = "scorer"
    can_verify: bool = False


def _registry(request: Request) -> Any:
    registry = getattr(request.app.state, "agent_registry", None)
    if registry is None:
        raise HTTPException(503, "Agent registry is unavailable")
    return registry


def _tenant(request: Request, header: str | None) -> str:
    return str(getattr(request.state, "tenant_id", None) or header or "")


def _owner(request: Request) -> None:
    role = getattr(request.state, "key_role", None)
    if role not in {None, "owner"}:
        raise HTTPException(403, "Owner role required")


def _principal(request: Request, tenant: str, space_id: str, key_id: str | None,
               agent_id: UUID | None) -> Any:
    principal = getattr(request.state, "agent_principal", None)
    if principal is not None:
        return principal
    if key_id is None:
        return _registry(request).authenticate(tenant, space_id, "owner", owner=True)
    try:
        return _registry(request).authenticate(tenant, space_id, key_id, agent_id)
    except AgentPermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


@router.post("/spaces/{space_id}/agents", status_code=201)
def create_agent(space_id: str, body: AgentBody, request: Request,
                 x_tenant_id: str | None = Header(default=None)) -> dict[str, Any]:
    _owner(request)
    try:
        view = _registry(request).register(
            _tenant(request, x_tenant_id), space_id, AgentCreate(**body.model_dump()),
        )
    except AgentError as exc:
        raise HTTPException(409, str(exc)) from exc
    return asdict(view)


@router.get("/spaces/{space_id}/agents")
def list_agents(space_id: str, request: Request,
                x_tenant_id: str | None = Header(default=None)) -> dict[str, Any]:
    _owner(request)
    tenant = _tenant(request, x_tenant_id)
    return {"items": [asdict(row) for row in _registry(request).list(tenant, space_id)]}


@router.patch("/spaces/{space_id}/agents/{agent_id}")
def patch_agent(space_id: str, agent_id: UUID, body: AgentPatchBody, request: Request,
                x_tenant_id: str | None = Header(default=None)) -> dict[str, Any]:
    _owner(request)
    try:
        view = _registry(request).patch(
            _tenant(request, x_tenant_id), space_id, agent_id, AgentPatch(**body.model_dump()),
        )
    except AgentPermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(409, str(exc)) from exc
    return asdict(view)


@router.post("/spaces/{space_id}/agents/{agent_id}/credentials", status_code=201)
def bind_credential(space_id: str, agent_id: UUID, body: CredentialBody, request: Request,
                    x_tenant_id: str | None = Header(default=None)) -> dict[str, Any]:
    _owner(request)
    try:
        principal = _registry(request).bind_key(
            _tenant(request, x_tenant_id), space_id, agent_id, body.key_id,
            role=body.role, can_verify=body.can_verify,
        )
    except AgentError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"space_id": space_id, "agent_id": str(agent_id), "key_id": principal.key_id,
            "role": principal.role, "can_verify": principal.can_verify}


@router.get("/spaces/{space_id}/agents/{agent_id}/importance")
def agent_importance(space_id: str, agent_id: UUID, request: Request,
                     category: str = Query(min_length=1),
                     epoch: int = Query(ge=0),
                     map_revision: int = Query(ge=0),
                     factors: str = Query(min_length=1),
                     x_tenant_id: str | None = Header(default=None),
                     x_agent_key: str | None = Header(default=None),
                     x_agent_id: UUID | None = Header(default=None)) -> dict[str, Any]:
    tenant = _tenant(request, x_tenant_id)
    principal = _principal(request, tenant, space_id, x_agent_key, x_agent_id)
    try:
        value = _registry(request).importance(
            principal, agent_id=agent_id, category=category, epoch=epoch,
            map_revision=map_revision, factors=tuple(part.strip() for part in factors.split(",") if part.strip()),
        )
    except AgentPermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return asdict(value)


@router.get("/spaces/{space_id}/agents/{agent_id}/gate")
def agent_gate(space_id: str, agent_id: UUID, request: Request,
               category: str = Query(min_length=1),
               x_tenant_id: str | None = Header(default=None),
               x_agent_key: str | None = Header(default=None),
               x_agent_id: UUID | None = Header(default=None)) -> dict[str, Any]:
    tenant = _tenant(request, x_tenant_id)
    principal = _principal(request, tenant, space_id, x_agent_key, x_agent_id)
    try:
        return asdict(_registry(request).gate(principal, agent_id=agent_id, category=category))
    except AgentPermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


__all__ = ["router"]
