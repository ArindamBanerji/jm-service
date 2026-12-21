"""Epoch authoring and CAS activation endpoints."""
from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request
from sqlalchemy import insert, select

from jm_hosted.auth import tenant_id
from jm_hosted.db.models import entity_epochs, spaces
from jm_hosted.models import Epoch, EpochActivate, EpochCreate, EpochPage
from jm_hosted.scoring.epochs import EpochCASConflict, EpochError, activate_persisted_epoch
from jm_hosted.scoring.expressions import ExpressionCompileError, ExpressionCompiler

router = APIRouter()


def _view(row: Any) -> Epoch:
    return Epoch(id=UUID(str(row["id"])), epoch=int(row["epoch"]), state=row["state"],
                 geometry_hash=str(row["geometry_hash"]), categories=list(row["categories"]),
                 actions=list(row["actions"]), factors=list(row["factors"]),
                 expressions=dict(row["expressions"]), prior=row["prior"],
                 parent_epoch=row["parent_epoch"])


@router.post("/spaces/{space_id}/epochs", response_model=Epoch, status_code=201)
async def create_epoch(space_id: UUID, payload: EpochCreate, request: Request,
                       tenant: str = Depends(tenant_id)) -> Epoch:
    try:
        compiler = ExpressionCompiler(payload.expressions)
        for expression in payload.expressions.values():
            compiler.compile(expression)
    except ExpressionCompileError as exc:
        raise HTTPException(422, str(exc)) from exc
    if request.app.state.in_memory:
        try:
            definition = request.app.state.entity_epochs.create(
                tenant_id=tenant, space_id=space_id, categories=payload.categories,
                actions=payload.actions, factors=payload.factors, expressions=payload.expressions,
                prior=payload.prior, parent_epoch=payload.parent_epoch)
        except EpochError as exc:
            raise HTTPException(422, str(exc)) from exc
        return Epoch(id=definition.id, epoch=definition.epoch, state=definition.state,
                     geometry_hash=definition.geometry_hash, categories=list(definition.categories),
                     actions=list(definition.actions), factors=list(definition.factors),
                     expressions=dict(definition.expressions), prior=definition.prior,
                     parent_epoch=definition.parent_epoch)
    async with request.app.state.store.sessions() as session:
        space = (await session.execute(select(spaces).where(
            spaces.c.id == str(space_id), spaces.c.tenant_id == tenant))).mappings().first()
        if space is None:
            raise HTTPException(404, "Space not found")
        current = await session.scalar(select(entity_epochs.c.epoch).where(
            entity_epochs.c.space_id == str(space_id)).order_by(entity_epochs.c.epoch.desc()).limit(1))
        number = int(current or -1) + 1
        from jm_hosted.scoring.epochs import geometry_hash
        normalized = payload.model_dump(mode="json")
        row = {"id": str(uuid4()), "tenant_id": tenant,
               "space_id": str(space_id), "epoch": number, "state": "draft",
               "geometry_hash": geometry_hash(categories=payload.categories, actions=payload.actions,
                                               factors=payload.factors, expressions=payload.expressions,
                                               prior=payload.prior), "categories": payload.categories,
               "actions": payload.actions, "factors": payload.factors,
               "expressions": payload.expressions, "prior": normalized["prior"],
               "parent_epoch": payload.parent_epoch}
        await session.execute(insert(entity_epochs).values(**row))
        return _view(row)


@router.get("/spaces/{space_id}/epochs", response_model=EpochPage)
async def list_epochs(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> EpochPage:
    if request.app.state.in_memory:
        rows = [item for item in request.app.state.entity_epochs._epochs.get((tenant, space_id), [])]
        return EpochPage(items=[Epoch(id=item.id, epoch=item.epoch, state=item.state,
                                      geometry_hash=item.geometry_hash, categories=list(item.categories),
                                      actions=list(item.actions), factors=list(item.factors),
                                      expressions=dict(item.expressions), prior=item.prior,
                                      parent_epoch=item.parent_epoch) for item in rows], next_cursor=None)
    async with request.app.state.store.sessions() as session:
        rows = list((await session.execute(select(entity_epochs).join(spaces).where(
            spaces.c.tenant_id == tenant, entity_epochs.c.space_id == str(space_id)).order_by(
                entity_epochs.c.epoch))).mappings())
    return EpochPage(items=[_view(row) for row in rows], next_cursor=None)


@router.post("/spaces/{space_id}/epochs/{epoch_id}/activate", response_model=Epoch)
async def activate_epoch(space_id: UUID, epoch_id: UUID, payload: EpochActivate, request: Request,
                         tenant: str = Depends(tenant_id)) -> Epoch:
    try:
        if request.app.state.in_memory:
            with request.app.state.write_lock:
                reset = request.app.state.entity_epochs.activate(tenant, space_id, int(
                    next(item.epoch for item in request.app.state.entity_epochs._epochs[(tenant, space_id)]
                         if item.id == epoch_id)), expected_epoch=payload.expected_epoch,
                    warm_start=payload.warm_start)
                row = next(item for item in request.app.state.entity_epochs._epochs[(tenant, space_id)] if item.epoch == reset.epoch)
                return Epoch(id=row.id, epoch=row.epoch, state=row.state, geometry_hash=row.geometry_hash,
                             categories=list(row.categories), actions=list(row.actions), factors=list(row.factors),
                             expressions=dict(row.expressions), prior=row.prior, parent_epoch=row.parent_epoch)
        async with request.app.state.store.space_write(tenant) as session:
            target = await activate_persisted_epoch(session, tenant_id=tenant, space_id=str(space_id),
                                                    epoch_id=str(epoch_id), expected_epoch=payload.expected_epoch,
                                                    secret=request.app.state.settings.zdr_master_key.encode(),
                                                    warm_start=payload.warm_start)
            return _view(target)
    except EpochCASConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (EpochError, StopIteration, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc
