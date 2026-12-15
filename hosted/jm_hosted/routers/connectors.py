"""Tenant-scoped connector management routes."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from jm_hosted.auth import tenant_id
from jm_hosted.connectors.google_calendar import GoogleCalendarConnector
from jm_hosted.connectors.hubspot import HubSpotMockAdapter
from jm_hosted.connectors.slack import SlackConnector
from jm_hosted.connectors.worker import ConnectorWorker

router = APIRouter()


class CandidateDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept", "reject"]


def _worker(request: Request, tenant: str, provider: str = "hubspot") -> ConnectorWorker:
    workers: dict[str, ConnectorWorker] = request.app.state.connector_workers
    key = tenant if provider == "hubspot" else f"{tenant}:{provider}"
    worker = workers.get(key)
    if worker is None:
        connector = (HubSpotMockAdapter() if provider == "hubspot" else
                     GoogleCalendarConnector() if provider == "google_calendar" else SlackConnector())
        worker = ConnectorWorker(connector, tenant_id=tenant)
        workers[key] = worker
    return worker


@router.post("/connectors/hubspot/sync")
async def sync_hubspot(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant)
    worker.run_once()
    return {"tenant_id": tenant, "status": worker.health(), "processed": worker.stats.processed,
            "errors": worker.stats.errors, "skipped_duplicates": worker.stats.skipped_duplicates}


@router.get("/connectors/hubspot/status")
async def hubspot_status(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant)
    health = worker.health()
    return {"tenant_id": tenant, "last_sync": health.get("last_synced_at"),
            "event_count": health.get("worker_processed", 0), "error_count": health.get("worker_errors", 0),
            "rate_limit_remaining": health.get("rate_limit_remaining", 0), "health": health}


@router.post("/connectors/slack/sync")
async def sync_slack(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant, "slack")
    worker.run_once()
    return {"tenant_id": tenant, "status": worker.health(), "processed": worker.stats.processed,
            "errors": worker.stats.errors, "skipped_duplicates": worker.stats.skipped_duplicates}


@router.get("/connectors/slack/status")
async def slack_status(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant, "slack")
    health = worker.health()
    return {"tenant_id": tenant, "last_sync": health.get("last_synced_at"),
            "message_count": health.get("message_count", worker.stats.processed),
            "error_count": health.get("worker_errors", 0), "health": health}


@router.post("/connectors/google_calendar/sync")
async def sync_google_calendar(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant, "google_calendar")
    worker.run_once()
    return {"tenant_id": tenant, "status": worker.health(), "processed": worker.stats.processed,
            "errors": worker.stats.errors, "skipped_duplicates": worker.stats.skipped_duplicates}


@router.get("/connectors/google_calendar/status")
async def google_calendar_status(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant, "google_calendar")
    health = worker.health()
    return {"tenant_id": tenant, "last_sync": health.get("last_synced_at"),
            "event_count": health.get("worker_processed", 0), "error_count": health.get("worker_errors", 0),
            "rate_limit_remaining": health.get("rate_limit_remaining", 0), "health": health}


@router.get("/connectors/resolution/stats")
async def resolution_stats(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant)
    stats = dict(worker.resolver.metrics())
    stats.update({"tenant_id": tenant, "candidate_count": len(worker.resolver.pending_candidates()),
                  "last_batch": worker.last_batch_metrics})
    return stats


@router.get("/connectors/resolution/candidates")
async def resolution_candidates(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant)
    return {"items": [asdict(candidate) for candidate in worker.resolver.pending_candidates()]}


@router.post("/connectors/resolution/candidates/{candidate_id}/resolve")
async def resolve_candidate(candidate_id: str, payload: CandidateDecision, request: Request,
                            tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    worker = _worker(request, tenant)
    try:
        result = (worker.resolver.accept_candidate(candidate_id) if payload.decision == "accept"
                  else worker.resolver.reject_candidate(candidate_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Resolution candidate not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    current_entities = {str(entity["id"]): entity for entity in worker.resolver.iter_entities()}
    for entity_id in list(worker.store.entities):
        if entity_id not in current_entities:
            worker.store.entities.pop(entity_id, None)
    for entity in current_entities.values():
        worker.store.upsert(entity)
    return {"tenant_id": tenant, **result}
