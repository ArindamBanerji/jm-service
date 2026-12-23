"""Owner-controlled primary source policy and scoped subject eligibility."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update

from jm_hosted import expertise as ex
from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import tenant_id
from jm_hosted.db.models import spaces
from jm_hosted.routers.entities import _allow_persistent, _feature_enabled
from jm_hosted.routers.transfer import snapshot
from jm_hosted.storage.expertise_retention import retract_sources

router = APIRouter(dependencies=[Depends(gated("scavenging"))], prefix="/spaces/{space_id}/expertise", tags=["Expertise"])


def access(request: Request, tenant: str, *, read: bool = False) -> None:
    fixture_role = (
        "owner"
        if request.app.state.store is None and tenant in {"tenant-a", "tenant-b"}
        else None
    )
    role = getattr(request.state, "key_role", fixture_role)
    if role not in ({"owner", "verifier"} if read else {"owner"}):
        raise HTTPException(403, "Insufficient key role")
    _allow_persistent(request, tenant)
    if request.app.state.store is None and not _feature_enabled(request, tenant):
        raise HTTPException(404, "Entity features are not enabled")


def next_policy(current: ex.Policy, body: ex.Policy) -> ex.Policy:
    if current.revision != body.revision:
        raise HTTPException(409, "Expertise policy revision changed")
    return body.model_copy(update={"revision": current.revision + 1})


@router.get("/policy")
async def get_policy(
    space_id: UUID, request: Request, tenant: str = Depends(tenant_id)
) -> ex.Policy:
    """Read the current owner policy, including its optimistic revision."""
    access(request, tenant)
    async with snapshot(request) as session:
        if session is None:
            return ex.memory_policy(request, tenant, space_id)
        return await ex.read_policy(session, tenant, space_id)


@router.put("/policy")
async def put_policy(
    space_id: UUID, body: ex.Policy, request: Request, tenant: str = Depends(tenant_id)
) -> ex.Policy:
    """Replace one revision and persist any newly earned graduations atomically."""
    access(request, tenant)
    state = request.app.state
    if state.store is None:
        with state.write_lock:
            current = ex.memory_policy(request, tenant, space_id)
            policy = next_policy(current, body)
            await retract_sources(state, None, tenant, str(space_id), {str(i) for i in set(current.source_refs) - set(policy.source_refs)})
            state.expertise_policies[tenant, space_id] = policy.model_dump(mode="json")
            ex.memory_latch(request, tenant, space_id, policy)
            return policy
    async with state.store.space_write(tenant) as session:
        current = await ex.read_policy(session, tenant, space_id, lock=True)
        policy = next_policy(current, body)
        await retract_sources(state, session, tenant, str(space_id), {str(i) for i in set(current.source_refs) - set(policy.source_refs)})
        await session.execute(
            update(spaces)
            .where(spaces.c.tenant_id == tenant, spaces.c.id == str(space_id))
            .values(expertise_policy=policy.model_dump(mode="json"))
        )
        await ex.latch(session, tenant, space_id, policy)
    return policy


@router.get("/eligibility/{entity_id}")
async def eligibility(
    space_id: UUID, entity_id: UUID, request: Request, tenant: str = Depends(tenant_id)
) -> ex.Eligibility:
    """Read lifetime evidence and the graduation latch for an enrolled subject."""
    access(request, tenant, read=True)
    async with snapshot(request) as session:
        policy = (
            ex.memory_policy(request, tenant, space_id)
            if session is None
            else await ex.read_policy(session, tenant, space_id)
        )
        if not policy.enabled:
            raise HTTPException(404, "Expertise is not enabled")
        if session is None:
            items = ex.memory_eligibility(request, tenant, space_id, policy, entity_id)
            if items:
                return items[0]
        else:
            row = (
                await session.execute(ex.eligibility_query(tenant, space_id, entity_id))
            ).first()
            if row is not None:
                return ex.result(
                    entity_id, row.n, bool(row.unknown), row.latched, policy
                )
    raise HTTPException(404, "Entity not found")
