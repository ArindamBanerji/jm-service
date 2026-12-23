"""Tenant-scoped rolling quality drift endpoints."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import tenant_id
from jm_hosted.drift import DriftDetector

router = APIRouter(dependencies=[Depends(gated("drift"))])


async def _ensure_space(request: Request, tenant: str, space_id: UUID) -> None:
    store = request.app.state.store
    if store is not None:
        if await store.space(tenant, str(space_id)) is None:
            raise HTTPException(404, "Space not found")
        return
    if (tenant, space_id) not in request.app.state.spaces:
        raise HTTPException(404, "Space not found")


def _get_detector(request: Request, tenant: str, space_id: UUID) -> DriftDetector:
    key = (tenant, space_id)
    return request.app.state.drift_detectors.setdefault(key, DriftDetector())


@router.get("/spaces/{space_id}/drift")
async def get_drift(space_id: UUID, request: Request,
                    tenant: str = Depends(tenant_id)) -> dict[str, object]:
    await _ensure_space(request, tenant, space_id)
    return _get_detector(request, tenant, space_id).check().as_dict()


@router.get("/spaces/{space_id}/drift/history")
async def get_drift_history(space_id: UUID, request: Request,
                            window: int = Query(5, ge=1, le=100),
                            tenant: str = Depends(tenant_id)) -> dict[str, object]:
    await _ensure_space(request, tenant, space_id)
    return {"history": [report.as_dict() for report in
                         _get_detector(request, tenant, space_id).history(window)]}
