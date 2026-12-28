"""Task ownership, lifecycle and counters shared by receipt and task transactions."""
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.db.models import tasks
from jm_hosted.models.task import Task, TaskCreate
from jm_hosted.timing import server_now


async def find(request: Request, session: AsyncSession | None, tenant: str, space: UUID,
               task_id: UUID, *, lock: bool = False) -> Task | None:
    if session is None:
        return request.app.state.tasks.get((tenant, space, task_id))
    query = select(tasks).filter_by(id=str(task_id), tenant_id=tenant, space_id=str(space))
    row = (await session.execute(query.with_for_update() if lock else query)).mappings().first()
    if row is None:
        return None
    return Task.model_validate({key: row[key] for key in Task.model_fields})


async def create(request: Request, session: AsyncSession | None, tenant: str, space: UUID,
                 body: TaskCreate, *, report_replay: bool = True) -> Task:
    task_id = body.task_id or uuid4()
    task = Task(id=task_id, space_id=space, agent_id=body.agent_id, name=body.name,
                metadata=body.metadata, expected_steps=body.expected_steps, status="open",
                created_at=server_now(), completed_at=None, decision_count=0, verified_count=0, verified_correct=0)
    if session is None:
        if not any(key[2] == task_id for key in request.app.state.tasks):
            request.app.state.tasks[tenant, space, task_id] = task
            return task
    else:
        insert = (sqlite_insert(tasks).on_conflict_do_nothing(index_elements=["id"])
                  if session.get_bind().dialect.name == "sqlite" else
                  pg_insert(tasks).on_conflict_do_nothing(index_elements=["id"]))
        values = task.model_dump(exclude={"accuracy"})
        values.update(id=str(task.id), tenant_id=tenant, space_id=str(space),
                      agent_id=str(body.agent_id) if body.agent_id else None)
        stmt = insert.values(**values).returning(tasks.c.id)
        if await session.scalar(stmt):
            return task
    existing = await find(request, session, tenant, space, task_id, lock=True)
    if existing is None:
        raise HTTPException(404, "Task not found")
    if (existing.name, existing.agent_id, existing.expected_steps) != (body.name, body.agent_id, body.expected_steps):
        raise HTTPException(409, "Task ID already has a different configuration")
    if report_replay:
        request.state.replay = True
    return existing


async def for_decision(request: Request, session: AsyncSession | None, tenant: str, space: UUID,
                       task_id: UUID, *, allow_create: bool = False) -> Task:
    task = await find(request, session, tenant, space, task_id, lock=True)
    if task is None and allow_create:
        task = await create(request, session, tenant, space, TaskCreate(name=str(task_id), task_id=task_id),
                            report_replay=False)
    if task is None:
        raise HTTPException(404, "Task not found")
    if task.status != "open":
        raise HTTPException(409, "Task is closed")
    return task


def review_task(issued: UUID | None, supplied: UUID | None) -> UUID | None:
    if issued and supplied and issued != supplied:
        raise HTTPException(409, "Receipt already belongs to another task")
    return issued or supplied


async def save(request: Request, session: AsyncSession | None, tenant: str, task: Task) -> None:
    if session is None:
        request.app.state.tasks[tenant, task.space_id, task.id] = task
    else:
        fields = {"status", "completed_at", "metadata", "decision_count", "verified_count", "verified_correct"}
        await session.execute(update(tasks).filter_by(tenant_id=tenant, space_id=str(task.space_id), id=str(task.id))
                              .values(**task.model_dump(include=fields)))


async def advance(request: Request, session: AsyncSession | None, tenant: str, task: Task,
                  *, issued: bool, verdict: str | None = None) -> None:
    count = task.decision_count + int(issued)
    verified = task.verified_count + int(verdict in ("CONFIRM", "OVERRIDE"))
    updated = task.model_copy(update={"decision_count": count, "verified_count": verified,
                                      "verified_correct": task.verified_correct + int(verdict == "CONFIRM")})
    if task.expected_steps and verified == count and verified >= task.expected_steps:
        updated = updated.model_copy(update={"status": "completed", "completed_at": server_now()})
    await save(request, session, tenant, updated)
