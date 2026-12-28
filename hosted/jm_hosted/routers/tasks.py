"""Track the decisions and verified outcomes of one invocation."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.auth import require_role, tenant_id
from jm_hosted.db.models import decisions, observations, spaces, tasks
from jm_hosted.models.task import Task, TaskCreate, TaskDecision, TaskDetail, TaskPage, TaskPatch, TaskStatus
from jm_hosted.routers import agents
from jm_hosted.storage import tasks as tracking
from jm_hosted.timing import server_now

router = APIRouter(prefix="/spaces/{space_id}/tasks")


@asynccontextmanager
async def scope(request: Request, tenant: str, space: UUID, *, write: bool = False) -> AsyncIterator[AsyncSession | None]:
    store = request.app.state.store
    if store is None:
        async with request.app.state.task_lock:
            if (tenant, space) not in request.app.state.spaces:
                raise HTTPException(404, "Space not found")
            yield None
    else:
        async with (store.space_write(tenant) if write else store.sessions()) as session:
            if not await session.scalar(select(spaces.c.id).filter_by(id=str(space), tenant_id=tenant, deleted_at=None)):
                raise HTTPException(404, "Space not found")
            yield session


@router.post("", status_code=201)
async def create_task(space_id: UUID, body: TaskCreate, request: Request, tenant: str = Depends(tenant_id)) -> Task:
    require_role(request, {"owner", "scorer"})
    async with scope(request, tenant, space_id, write=True) as session:
        if body.agent_id is not None:
            agent = await agents.record(request, tenant, body.agent_id, session)
            if agent.space_id != space_id:
                raise HTTPException(404, "Agent not found in this space")
        return await tracking.create(request, session, tenant, space_id, body)


def utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


@router.get("")
async def list_tasks(space_id: UUID, request: Request, status: TaskStatus | None = None, agent_id: UUID | None = None,
                     since: datetime | None = None, until: datetime | None = None,
                     cursor: UUID | None = None, limit: int = Query(50, ge=1, le=100),
                     tenant: str = Depends(tenant_id)) -> TaskPage:
    require_role(request, {"owner", "scorer", "verifier"})
    since, until = utc(since), utc(until)
    if since and until and since >= until:
        raise HTTPException(422, "since must precede until")
    async with scope(request, tenant, space_id) as session:
        if session is None:
            items = sorted((task for (owner, space, _), task in request.app.state.tasks.items()
                            if owner == tenant and space == space_id and (not cursor or task.id > cursor)
                            and (not status or task.status == status) and (not agent_id or task.agent_id == agent_id)
                            and (not since or task.created_at >= since) and (not until or task.created_at < until)),
                           key=lambda task: task.id)[:limit + 1]
        else:
            query = select(tasks).filter_by(tenant_id=tenant, space_id=str(space_id))
            if status:
                query = query.where(tasks.c.status == status)
            if agent_id:
                query = query.where(tasks.c.agent_id == str(agent_id))
            if cursor:
                query = query.where(tasks.c.id > str(cursor))
            if since:
                query = query.where(tasks.c.created_at >= since)
            if until:
                query = query.where(tasks.c.created_at < until)
            rows = (await session.execute(query.order_by(tasks.c.id).limit(limit + 1))).mappings()
            items = [Task.model_validate({key: row[key] for key in Task.model_fields}) for row in rows]
        return TaskPage(items=items[:limit], next_cursor=items[limit - 1].id if len(items) > limit else None)


@router.get("/{task_id}")
async def get_task(space_id: UUID, task_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> TaskDetail:
    require_role(request, {"owner", "scorer", "verifier"})
    async with scope(request, tenant, space_id) as session:
        task = await tracking.find(request, session, tenant, space_id, task_id, lock=True)
        if task is None:
            raise HTTPException(404, "Task not found")
        if session is None:
            source = [(d.receipt_id, d.category, d.recommended_action, request.app.state.finals.get(d.receipt_id))
                      for d in request.app.state.decisions.values()
                      if d.tenant == tenant and d.space_id == space_id and d.task_id == task_id]
        else:
            final = and_(observations.c.receipt_id == decisions.c.receipt_id,
                         observations.c.verdict.in_(("CONFIRM", "OVERRIDE")))
            query = select(decisions.c.receipt_id, decisions.c.category, decisions.c.action, observations.c.verdict
                           ).select_from(decisions.outerjoin(observations, final)).where(
                decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id), decisions.c.task_id == str(task_id)
            ).order_by(decisions.c.scored_at, decisions.c.receipt_id)
            source = [(r, c, a, v) for r, c, a, v in await session.execute(query)]
        entries = [TaskDecision(receipt_id=r, category=c, action=a, verified=v is not None,
                                correct=None if v is None else v == "CONFIRM") for r, c, a, v in source]
        return TaskDetail(**task.model_dump(exclude={"accuracy"}), decisions=entries)


@router.patch("/{task_id}")
async def patch_task(space_id: UUID, task_id: UUID, body: TaskPatch, request: Request,
                     tenant: str = Depends(tenant_id)) -> Task:
    require_role(request, {"owner", "scorer", "verifier"})
    async with scope(request, tenant, space_id, write=True) as session:
        task = await tracking.find(request, session, tenant, space_id, task_id, lock=True)
        if task is None:
            raise HTTPException(404, "Task not found")
        if body.status is not None and task.status != "open":
            raise HTTPException(409, "Task is already closed")
        if body.status and body.status != "open":
            task = task.model_copy(update={"status": body.status, "completed_at": server_now()})
        if body.metadata is not None:
            task = task.model_copy(update={"metadata": body.metadata})
        await tracking.save(request, session, tenant, task)
        return task


@router.post("/{task_id}/complete")
async def complete_task(space_id: UUID, task_id: UUID, request: Request,
                        tenant: str = Depends(tenant_id)) -> Task:
    return await patch_task(space_id, task_id, TaskPatch(status="completed"), request, tenant)
