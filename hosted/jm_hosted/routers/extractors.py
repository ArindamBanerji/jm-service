"""Owner administration for the space's approved extractor bindings."""

from collections import OrderedDict
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException

from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import tenant_id
from jm_hosted.safety.extractor_destination import resolve
from jm_hosted.scoring.external_adapters import Plugin
from jm_hosted.scoring.extractor_adapters import ExtractorHealth, ExtractorInfo
from jm_hosted.storage.expertise_intake import transaction
from jm_hosted.storage.extractor_registry import (
    ExtractorRegistry,
    PluginName,
    Provision,
    Registration,
    cached_health,
    reserve_external_call,
)

router = APIRouter(dependencies=[Depends(gated("scavenging"))], prefix="/spaces/{space_id}/extractors", tags=["Expertise"])


@router.post("", status_code=201)
async def register(
    space_id: UUID,
    body: Registration,
    request: Request,
    tenant: str = Depends(tenant_id),
) -> ExtractorInfo:
    """Approve one destination and enrolled sources. A revision is required for replacement."""
    async with transaction(request, tenant, space_id) as tx:
        if not tx.policy.external_extraction or not set(body.source_refs).issubset(
            tx.policy.source_refs
        ):
            raise HTTPException(403, "External extraction consent required")
    try:
        target, _ = await resolve(body.destination)
    except (ValueError, OSError, TimeoutError, httpx.InvalidURL):
        raise HTTPException(422, "A public HTTPS destination is required") from None
    async with transaction(request, tenant, space_id) as tx:
        return await ExtractorRegistry(tx).register(
            tenant, body.model_copy(update={"destination": str(target)})
        )


@router.get("")
async def available(
    space_id: UUID, request: Request, tenant: str = Depends(tenant_id)
) -> list[ExtractorInfo]:
    """List built-ins and redacted registrations approved for this space."""
    async with transaction(request, tenant, space_id) as tx:
        return await ExtractorRegistry(tx).list_available(tenant)


@router.put("/{name}/credential")
async def provision(
    space_id: UUID,
    name: PluginName,
    body: Provision,
    request: Request,
    tenant: str = Depends(tenant_id),
) -> ExtractorInfo:
    """Provision or rotate a write-only credential on its current approved binding."""
    async with transaction(request, tenant, space_id) as tx:
        return await ExtractorRegistry(tx).provision(name, body)


@router.delete("/{name}", status_code=204)
async def deregister(
    space_id: UUID, name: PluginName, request: Request, tenant: str = Depends(tenant_id)
) -> None:
    """Revoke the space binding and remove the credential."""
    async with transaction(request, tenant, space_id) as tx:
        await ExtractorRegistry(tx).deregister(name)


@router.get("/{name}/health")
async def health(
    space_id: UUID, name: PluginName, request: Request, tenant: str = Depends(tenant_id)
) -> ExtractorHealth:
    """Check readiness without holding a database lock during the bounded HTTPS probe."""
    async with transaction(request, tenant, space_id) as tx:
        adapter = await ExtractorRegistry(tx).get(name, tenant)
        if adapter is None:
            raise HTTPException(404, "Extractor not found")
    if isinstance(adapter, Plugin) and adapter.token is not None:
        async def authorize_probe() -> None:
            async with transaction(request, tenant, space_id, billing=True) as current:
                live = await ExtractorRegistry(current).get(name, tenant)
                if not isinstance(live, Plugin) or not live.token or live.info != adapter.info:
                    raise HTTPException(409, "Extractor binding changed")
                await reserve_external_call(current, live)

        adapter.authorize_dispatch = authorize_probe
    state = request.app.state
    if not hasattr(state, "extractor_health_cache"):
        state.extractor_health_cache = OrderedDict()
    return await cached_health(state.extractor_health_cache, adapter)
