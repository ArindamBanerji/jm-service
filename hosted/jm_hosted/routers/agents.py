"""Tenant-scoped eval agents. Each version starts with a fresh receipt history."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.feature_gate import access_plan, gate
from jm_hosted.contracts import IdempotencyKey
from jm_hosted.db.models import eval_agents, spaces
from jm_hosted.models import ExplicitScoreIn, Jev, Score, SpaceCreate, Verification, VerifyIn
from jm_hosted.models.agent import AgentCreate, AgentPatch, AgentRecord, AgentStats, AgentSummary
from jm_hosted.routers import dashboard, jev, score, verify
from jm_hosted.routers.spaces import _memory_space, provision_space
from jm_hosted.scoring.scorer_wrapper import build_scorer, tensor
from jm_hosted.storage import flows
from jm_hosted.timing import server_now

router = APIRouter(prefix="/eval-agents")
record_columns = tuple(eval_agents.c[key] for key in AgentRecord.model_fields)


@asynccontextmanager
async def writing(request: Request, tenant: str) -> AsyncIterator[AsyncSession | None]:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        async with request.app.state.eval_agent_lock:
            yield None
    else:
        async with request.app.state.store.space_write(tenant) as session:
            yield session


async def record(request: Request, tenant: str, agent_id: UUID,
                 session: AsyncSession | None = None) -> AgentRecord:
    if request.app.state.store is None:
        row = request.app.state.eval_agents.get((tenant, agent_id))
        if row is not None and row.is_active:
            return AgentRecord.model_validate(row)
    else:
        query = select(*record_columns).filter_by(tenant_id=tenant, agent_id=str(agent_id), is_active=True)
        if session is None:
            async with request.app.state.store.sessions() as reader:
                row = (await reader.execute(query)).mappings().first()
        else:
            row = (await session.execute(query.with_for_update())).mappings().first()
        if row is not None:
            return AgentRecord.model_validate(dict(row))
    raise HTTPException(404, "Eval agent not found")


async def save(request: Request, tenant: str, agent: AgentRecord, session: AsyncSession | None,
               *, new: bool = False) -> None:
    if session is None:
        request.app.state.eval_agents[tenant, agent.agent_id] = agent
        return
    values = agent.model_dump()
    values.update(agent_id=str(agent.agent_id), space_id=str(agent.space_id))
    if new:
        await session.execute(insert(eval_agents).values(**values, tenant_id=tenant))
    else:
        await session.execute(update(eval_agents).filter_by(
            tenant_id=tenant, agent_id=str(agent.agent_id)).values(**values))


@router.post("", status_code=201)
async def register(payload: AgentCreate, request: Request, tenant: str = Depends(tenant_id)) -> AgentRecord:
    config = SpaceCreate.model_validate(payload.model_dump(include=set(SpaceCreate.model_fields)))
    agent_id = uuid4()
    async with writing(request, tenant) as session:
        space = await provision_space(config.model_copy(update={"name": f"eval-{agent_id}"}),
                                      request, tenant, session=session)
        now = server_now()
        agent = AgentRecord(agent_id=agent_id, space_id=space.id, name=config.name,
                            owner=payload.owner, version=payload.version, description=payload.description,
                            deployment_env=payload.deployment_env, created_at=now, updated_at=now, is_active=True)
        await save(request, tenant, agent, session, new=True)
        return agent


async def summary(request: Request, tenant: str, agent: AgentRecord) -> AgentSummary:
    stats = await dashboard.overview(request, tenant, agent.space_id, summary_only=True)
    delta = None
    if gate.check(access_plan(request), "je_v1"):
        delta = (await jev.get_jev(agent.space_id, request, tenant)).delta
    return AgentSummary(**agent.model_dump(), stats=AgentStats(
        decisions=stats["total_decisions"], accuracy=stats["accuracy"], jev_delta=delta))


@router.get("")
async def listing(request: Request, owner: str | None = None, deployment_env: str | None = None,
                  env: str | None = None, tenant: str = Depends(tenant_id)) -> list[AgentSummary]:
    require_role(request, {"owner"})
    if env is not None and deployment_env not in (None, env):
        raise HTTPException(422, "Conflicting deployment environment filters")
    filters = {k: v for k, v in {"owner": owner, "deployment_env": deployment_env or env}.items() if v is not None}
    if request.app.state.store is None:
        items = [v for (t, _), v in request.app.state.eval_agents.items() if t == tenant
                 and v.is_active and all(getattr(v, k) == value for k, value in filters.items())]
    else:
        query = select(*record_columns).filter_by(tenant_id=tenant, is_active=True, **filters).order_by(eval_agents.c.created_at)
        async with request.app.state.store.sessions() as session:
            items = [AgentRecord.model_validate(dict(row))
                     for row in (await session.execute(query)).mappings()]
    return [await summary(request, tenant, item) for item in items]


@router.get("/{agent_id}")
async def detail(agent_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> AgentSummary:
    require_role(request, {"owner"})
    return await summary(request, tenant, await record(request, tenant, agent_id))


async def warm_config(request: Request, tenant: str, space_id: UUID, session: AsyncSession | None) -> SpaceCreate:
    if session is None:
        with request.app.state.write_lock:
            config = _memory_space(request, tenant, space_id).config
            scorer = request.app.state.scorers.get((tenant, space_id)) or build_scorer(config)
            prior = tensor(scorer).flatten().tolist()
    else:
        row = (await session.execute(select(spaces).filter_by(
            tenant_id=tenant, id=str(space_id), deleted_at=None).with_for_update())).mappings().first()
        if row is None:
            raise HTTPException(404, "Space not found")
        config = SpaceCreate.model_validate(row["config"])
        secret = flows._checkpoint_secret(request.app.state.settings, row)
        prior = tensor(flows._scorer(row, tenant, secret)).flatten().tolist()
    # Date routing belongs to the old space. Duplicating its window would overlap that policy.
    return SpaceCreate.model_validate({**config.model_dump(), "name": f"eval-{uuid4()}", "prior": prior,
                                       "effective_from": None, "effective_until": None})


@router.patch("/{agent_id}")
async def patch(agent_id: UUID, payload: AgentPatch, request: Request, tenant: str = Depends(tenant_id)) -> AgentRecord:
    async with writing(request, tenant) as session:
        current = await record(request, tenant, agent_id, session)
        changes = payload.model_dump(exclude_unset=True)
        if payload.version is not None and payload.version != current.version:
            config = await warm_config(request, tenant, current.space_id, session)
            space = await provision_space(config, request, tenant, session=session)
            changes["space_id"] = space.id
        agent = current.model_copy(update={**changes, "updated_at": server_now()})
        await save(request, tenant, agent, session)
        return agent


@router.delete("/{agent_id}", status_code=204)
async def retire(agent_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> None:
    async with writing(request, tenant) as session:
        current = await record(request, tenant, agent_id, session)
        await save(request, tenant, current.model_copy(update={
            "is_active": False, "updated_at": server_now()}), session)


@router.get("/{agent_id}/space")
async def resolve(agent_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict[str, UUID]:
    require_role(request, {"owner", "scorer", "verifier"})
    return {"space_id": (await record(request, tenant, agent_id)).space_id}


@router.post("/{agent_id}/score", response_model=Score, status_code=201)
async def agent_score(agent_id: UUID, payload: ExplicitScoreIn, request: Request, idempotency_key: IdempotencyKey,
                      tenant: str = Depends(tenant_id)) -> Score | JSONResponse:
    space = await record(request, tenant, agent_id)
    return await score.score(space.space_id, payload, request, idempotency_key, tenant)


@router.post("/{agent_id}/verify")
async def agent_verify(agent_id: UUID, payload: VerifyIn, request: Request, pending_review: bool = False,
                       tenant: str = Depends(tenant_id)) -> Verification:
    space = await record(request, tenant, agent_id)
    return await verify.verify(space.space_id, payload, request, tenant, pending_review)


@router.get("/{agent_id}/jev")
async def agent_jev(agent_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> Jev:
    space = await record(request, tenant, agent_id)
    return await jev.get_jev(space.space_id, request, tenant)
