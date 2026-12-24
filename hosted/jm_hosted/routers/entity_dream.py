"""Owner-controlled Dream rules, manual runs and paid schedules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from jm_hosted._typing import Request
from sqlalchemy import insert, select, update

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.billing.metering import current_plan
from jm_hosted.db.models import entity_dream_rules, entity_dream_runs, entity_dream_schedules, entity_epochs, spaces
from jm_hosted.models import (
    DreamRule, DreamRuleCreate, DreamRulePage, DreamRun, DreamRunCreate, DreamRunPage,
    DreamSchedule, DreamScheduleCreate, DreamSchedulePage,
)
from jm_hosted.storage.entity_dream import DreamRuleError, create_rule, enqueue_run, validate_rule

router = APIRouter()


def _now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


def _rule(row: Any) -> DreamRule:
    return DreamRule(id=UUID(str(row["id"])), space_id=UUID(str(row["space_id"])), name=row["name"],
                     rule_version=int(row["rule_version"]), rule_type=row["rule_type"],
                     definition=dict(row["definition"]), status=row["status"])


def _run(row: Any) -> DreamRun:
    return DreamRun(id=UUID(str(row["id"])), space_id=UUID(str(row["space_id"])),
                    rule_id=UUID(str(row["rule_id"])), rule_version=int(row["rule_version"]),
                    epoch=int(row["epoch"]), trigger=row["trigger"], status=row["status"],
                    scheduled_for=row.get("scheduled_for"), created_at=row.get("created_at"))


def _schedule(row: Any) -> DreamSchedule:
    return DreamSchedule(id=UUID(str(row["id"])), space_id=UUID(str(row["space_id"])),
                         rule_id=UUID(str(row["rule_id"])), interval_seconds=int(row["interval_seconds"]),
                         enabled=bool(row["enabled"]), next_run_at=row.get("next_run_at"),
                         revision=int(row.get("revision") or 1))


def _memory(request: Request) -> dict[str, Any]:
    state = request.app.state
    if not hasattr(state, "dream_rules"):
        state.dream_rules = {}
        state.dream_runs = {}
        state.dream_schedules = {}
    return {"rules": state.dream_rules, "runs": state.dream_runs, "schedules": state.dream_schedules}


async def _plan(request: Request, tenant: str) -> str:
    if getattr(request.state, "rate_limit_exempt", False):
        return "enterprise"
    if request.app.state.store is None:
        return str(getattr(request.app.state, "dream_plan", "free"))
    async with request.app.state.store.sessions() as session:
        return await current_plan(session, tenant, _now())


async def _active_epoch(request: Request, tenant: str, space_id: UUID) -> int:
    if request.app.state.store is None:
        active = request.app.state.entity_epochs.active(tenant, space_id)
        return int(active.epoch) if active is not None else 0
    async with request.app.state.store.sessions() as session:
        return int((await session.scalar(select(entity_epochs.c.epoch).where(
            entity_epochs.c.tenant_id == tenant, entity_epochs.c.space_id == str(space_id),
            entity_epochs.c.state == "active").order_by(entity_epochs.c.epoch.desc()).limit(1))) or 0)


@router.post("/spaces/{space_id}/dream/rules", response_model=DreamRule, status_code=201)
async def add_rule(space_id: UUID, payload: DreamRuleCreate, request: Request,
                   tenant: str = Depends(tenant_id)) -> DreamRule:
    require_role(request, {"owner"})
    try:
        validate_rule(payload.rule_type, payload.definition)
    except DreamRuleError as exc:
        raise HTTPException(422, str(exc)) from exc
    if request.app.state.store is None:
        memory = _memory(request)
        key = (tenant, space_id, payload.name)
        previous = [row for row in memory["rules"].values() if row["tenant_id"] == tenant and
                    row["space_id"] == space_id and row["name"] == payload.name]
        row = {"id": uuid4(), "tenant_id": tenant, "space_id": space_id,
               "name": payload.name, "rule_version": max((int(item["rule_version"]) for item in previous), default=0) + 1,
               "rule_type": payload.rule_type, "definition": dict(payload.definition), "status": "active"}
        memory["rules"][row["id"]] = row
        return _rule(row)
    async with request.app.state.store.space_write(tenant) as session:
        space = await session.scalar(select(spaces.c.id).where(spaces.c.id == str(space_id), spaces.c.tenant_id == tenant))
        if space is None:
            raise HTTPException(404, "Space not found")
        try:
            row = await create_rule(session, tenant_id=tenant, space_id=str(space_id), name=payload.name,
                                    rule_type=payload.rule_type, definition=payload.definition)
        except DreamRuleError as exc:
            raise HTTPException(422, str(exc)) from exc
    return _rule(row)


@router.get("/spaces/{space_id}/dream/rules", response_model=DreamRulePage)
async def list_rules(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> DreamRulePage:
    require_role(request, {"owner", "scorer", "verifier"})
    if request.app.state.store is None:
        rows = [row for row in _memory(request)["rules"].values() if row["tenant_id"] == tenant and row["space_id"] == space_id]
    else:
        async with request.app.state.store.sessions() as session:
            rows = list((await session.execute(select(entity_dream_rules).where(
                entity_dream_rules.c.tenant_id == tenant, entity_dream_rules.c.space_id == str(space_id)
            ).order_by(entity_dream_rules.c.name, entity_dream_rules.c.rule_version))).mappings())
    return DreamRulePage(items=[_rule(row) for row in rows], next_cursor=None)


@router.post("/spaces/{space_id}/dream/runs", response_model=DreamRun, status_code=202)
async def start_run(space_id: UUID, payload: DreamRunCreate, request: Request,
                    tenant: str = Depends(tenant_id)) -> DreamRun:
    require_role(request, {"owner"})
    plan = await _plan(request, tenant)
    if not getattr(request.app.state.settings, "dream_enabled", True):
        raise HTTPException(404, "Dream is not enabled")
    if request.app.state.store is None:
        memory = _memory(request)
        rule = memory["rules"].get(payload.rule_id)
        if rule is None or rule["tenant_id"] != tenant or rule["space_id"] != space_id:
            raise HTTPException(404, "Dream rule not found")
        epoch = await _active_epoch(request, tenant, space_id)
        key = (tenant, space_id, epoch, rule["rule_version"])
        active = next((row for row in memory["runs"].values() if row.get("active_key") == key), None)
        if active is not None:
            return _run(active)
        row = {"id": uuid4(), "tenant_id": tenant, "space_id": space_id, "rule_id": payload.rule_id,
               "rule_version": rule["rule_version"], "epoch": epoch, "trigger": "manual", "status": "queued",
               "scheduled_for": None, "created_at": _now(), "active_key": key}
        memory["runs"][row["id"]] = row
        return _run(row)
    async with request.app.state.store.space_write(tenant) as session:
        rule = (await session.execute(select(entity_dream_rules).where(
            entity_dream_rules.c.id == str(payload.rule_id), entity_dream_rules.c.tenant_id == tenant,
            entity_dream_rules.c.space_id == str(space_id), entity_dream_rules.c.status == "active"))).mappings().first()
        if rule is None:
            raise HTTPException(404, "Dream rule not found")
        epoch = int(await session.scalar(select(entity_epochs.c.epoch).where(
            entity_epochs.c.tenant_id == tenant, entity_epochs.c.space_id == str(space_id),
            entity_epochs.c.state == "active").order_by(entity_epochs.c.epoch.desc()).limit(1)) or 0)
        row = await enqueue_run(session, tenant_id=tenant, space_id=str(space_id), rule=rule,
                                epoch=epoch, trigger="manual")
    return _run(row)


@router.get("/spaces/{space_id}/dream/runs", response_model=DreamRunPage)
async def list_runs(space_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                    limit: int = Query(default=50, ge=1, le=100)) -> DreamRunPage:
    require_role(request, {"owner", "scorer", "verifier"})
    if request.app.state.store is None:
        rows = sorted((row for row in _memory(request)["runs"].values()
                       if row["tenant_id"] == tenant and row["space_id"] == space_id),
                      key=lambda row: str(row["id"]), reverse=True)[:limit]
    else:
        async with request.app.state.store.sessions() as session:
            rows = list((await session.execute(select(entity_dream_runs).where(
                entity_dream_runs.c.tenant_id == tenant, entity_dream_runs.c.space_id == str(space_id)
            ).order_by(entity_dream_runs.c.created_at.desc()).limit(limit))).mappings())
    return DreamRunPage(items=[_run(row) for row in rows], next_cursor=None)


@router.post("/spaces/{space_id}/dream/schedules", response_model=DreamSchedule, status_code=201)
async def set_schedule(space_id: UUID, payload: DreamScheduleCreate, request: Request,
                       tenant: str = Depends(tenant_id)) -> DreamSchedule:
    require_role(request, {"owner"})
    plan = await _plan(request, tenant)
    if plan not in {"pro", "business", "enterprise"} and payload.enabled:
        raise HTTPException(403, "Dream schedules require Pro or Business")
    now = _now()
    if request.app.state.store is None:
        memory = _memory(request)
        rule = memory["rules"].get(payload.rule_id)
        if rule is None or rule["tenant_id"] != tenant or rule["space_id"] != space_id:
            raise HTTPException(404, "Dream rule not found")
        existing = next((row for row in memory["schedules"].values() if row["rule_id"] == payload.rule_id), None)
        row = existing or {"id": uuid4(), "tenant_id": tenant, "space_id": space_id,
                           "rule_id": payload.rule_id, "revision": 1}
        row.update(interval_seconds=payload.interval_seconds, enabled=payload.enabled,
                   next_run_at=now + timedelta(seconds=payload.interval_seconds) if payload.enabled else None)
        memory["schedules"][row["id"]] = row
        return _schedule(row)
    async with request.app.state.store.space_write(tenant) as session:
        rule = await session.scalar(select(entity_dream_rules.c.id).where(
            entity_dream_rules.c.id == str(payload.rule_id), entity_dream_rules.c.tenant_id == tenant,
            entity_dream_rules.c.space_id == str(space_id), entity_dream_rules.c.status == "active"))
        if rule is None:
            raise HTTPException(404, "Dream rule not found")
        existing = (await session.execute(select(entity_dream_schedules).where(
            entity_dream_schedules.c.rule_id == str(payload.rule_id),
            entity_dream_schedules.c.space_id == str(space_id)).with_for_update())).mappings().first()
        values = {"tenant_id": tenant, "space_id": str(space_id), "rule_id": str(payload.rule_id),
                  "interval_seconds": payload.interval_seconds, "enabled": payload.enabled,
                  "next_run_at": now + timedelta(seconds=payload.interval_seconds) if payload.enabled else None,
                  "updated_at": now}
        if existing is None:
            values["id"] = str(uuid4()); values["revision"] = 1
            await session.execute(insert(entity_dream_schedules).values(**values))
        else:
            await session.execute(update(entity_dream_schedules).where(
                entity_dream_schedules.c.id == existing["id"]).values(
                    **values, revision=entity_dream_schedules.c.revision + 1))
        row = (await session.execute(select(entity_dream_schedules).where(
            entity_dream_schedules.c.rule_id == str(payload.rule_id), entity_dream_schedules.c.space_id == str(space_id)))).mappings().one()
    return _schedule(row)


@router.patch("/spaces/{space_id}/dream/schedules/{schedule_id}", response_model=DreamSchedule)
async def toggle_schedule(space_id: UUID, schedule_id: UUID, request: Request,
                          enabled: bool = Query(...), tenant: str = Depends(tenant_id)) -> DreamSchedule:
    require_role(request, {"owner"})
    plan = await _plan(request, tenant)
    if enabled and plan not in {"pro", "business", "enterprise"}:
        raise HTTPException(403, "Dream schedules require Pro or Business")
    now = _now()
    if request.app.state.store is None:
        row = _memory(request)["schedules"].get(schedule_id)
        if row is None or row["tenant_id"] != tenant or row["space_id"] != space_id:
            raise HTTPException(404, "Dream schedule not found")
        row.update(enabled=enabled, next_run_at=now + timedelta(seconds=row["interval_seconds"]) if enabled else None,
                   revision=int(row["revision"]) + 1)
        return _schedule(row)
    async with request.app.state.store.space_write(tenant) as session:
        existing = (await session.execute(select(entity_dream_schedules).where(
            entity_dream_schedules.c.id == str(schedule_id), entity_dream_schedules.c.tenant_id == tenant,
            entity_dream_schedules.c.space_id == str(space_id)).with_for_update())).mappings().first()
        if existing is None:
            raise HTTPException(404, "Dream schedule not found")
        next_run = now + timedelta(seconds=int(existing["interval_seconds"])) if enabled else None
        await session.execute(update(entity_dream_schedules).where(
            entity_dream_schedules.c.id == str(schedule_id)).values(
                enabled=enabled, next_run_at=next_run,
                revision=entity_dream_schedules.c.revision + 1, updated_at=now))
        row = (await session.execute(select(entity_dream_schedules).where(
            entity_dream_schedules.c.id == str(schedule_id)))).mappings().one()
    return _schedule(row)


__all__ = ["router"]
