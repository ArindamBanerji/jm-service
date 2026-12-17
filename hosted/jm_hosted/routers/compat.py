"""Bounded SystemOne Choice adapter; delegates to the native score transaction."""
from __future__ import annotations

from uuid import UUID
from fastapi import APIRouter, Depends, Header, HTTPException
from jm_hosted._typing import Request

from fastapi.responses import JSONResponse
from jm_hosted.auth import tenant_id
from jm_hosted.models import CompatIn, CompatOut
from jm_hosted.routers.score import score
from jm_hosted.storage import flows
from jm_hosted.models import SpaceCreate

router = APIRouter()


@router.post("/compat/systemone", response_model=CompatOut, status_code=201)
async def systemone(payload: CompatIn, request: Request, tenant: str = Depends(tenant_id),
              idempotency_key: UUID = Header(alias="Idempotency-Key")) -> CompatOut | JSONResponse:
    if request.app.state.store is not None:
        row = await request.app.state.store.space(tenant, str(payload.space_id))
        if row is None:
            raise HTTPException(404, "Space not found")
        actions = SpaceCreate.model_validate(row["config"]).actions
    else:
        space = request.app.state.spaces.get((tenant, payload.space_id))
        if space is None:
            raise HTTPException(404, "Space not found")
        actions = space.config.actions
    if len(payload.questions) != 1:
        raise HTTPException(422, "Exactly one Choice question is required")
    question_name, question = next(iter(payload.questions.items()))
    if question.options != actions:
        raise HTTPException(422, "Choice options must match configured action order")
    result = await score(payload.space_id, payload.state, request, tenant, idempotency_key)
    if isinstance(result, JSONResponse):
        return result
    return CompatOut(answers={question_name: result.ranked[0]}, jm=result)
