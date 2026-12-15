"""Tenant-scoped connector management routes."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from jm_hosted.auth import require_role, tenant_id
from jm_hosted.connectors.google_calendar import GoogleCalendarConnector
from jm_hosted.connectors.hubspot import HubSpotMockAdapter
from jm_hosted.connectors.slack import SlackConnector
from jm_hosted.connectors.worker import ConnectorWorker
from jm_hosted.dream import DreamEnrichmentWorker, DreamScheduler
from jm_hosted.worker import register_dream_scheduler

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


def _dream_gate_open(request: Request, tenant: str) -> bool:
    statuses = getattr(request.app.state, "dream_gate_status", {})
    configured = statuses.get(tenant) if isinstance(statuses, dict) else None
    if configured is not None:
        return str(configured).upper() == "OPEN" if isinstance(configured, str) else bool(configured)
    return tenant not in getattr(request.app.state, "regime_closed", set())


def _dream_scheduler(request: Request, tenant: str) -> DreamScheduler:
    schedulers: dict[str, DreamScheduler] = getattr(request.app.state, "dream_schedulers", {})
    request.app.state.dream_schedulers = schedulers
    scheduler = schedulers.get(tenant)
    if scheduler is not None:
        return scheduler
    entities: dict[str, dict[str, Any]] = {}
    links: list[dict[str, Any]] = []
    connectors: dict[str, Any] = {}
    for key, connector_worker in request.app.state.connector_workers.items():
        if key == tenant or key.startswith(f"{tenant}:"):
            connectors[connector_worker.connector.provider] = connector_worker.connector
            entities.update({str(entity_id): dict(row) for entity_id, row in connector_worker.resolver.entities.items()})
            links.extend(dict(link) for link in connector_worker.store.links)
    for (owner, entity_id), row in request.app.state.entities.items():
        if owner == tenant:
            entities[str(entity_id)] = row
    dream_patterns = getattr(request.app.state, "dream_patterns", {})
    request.app.state.dream_patterns = dream_patterns
    tenant_patterns = dream_patterns.setdefault(tenant, [])
    enrichment = DreamEnrichmentWorker(
        connectors, tenant_id=tenant, entities=entities, links=links, patterns=tenant_patterns,
        conservation_gate=lambda: _dream_gate_open(request, tenant),
    )
    scheduler = DreamScheduler(enrichment, tenant_id=tenant)
    schedulers[tenant] = scheduler
    register_dream_scheduler(tenant, scheduler)
    _feed_dream_scheduler(request, tenant, scheduler)
    return scheduler


def _feed_dream_scheduler(request: Request, tenant: str, scheduler: DreamScheduler) -> None:
    for key, connector_worker in request.app.state.connector_workers.items():
        if key == tenant or key.startswith(f"{tenant}:"):
            scheduler.enqueue(connector_worker.pending_events(100))


def _ack_dream_events(request: Request, tenant: str, event_ids: list[str]) -> None:
    if not event_ids:
        return
    for key, connector_worker in request.app.state.connector_workers.items():
        if key == tenant or key.startswith(f"{tenant}:"):
            connector_worker.ack_events(event_ids)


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


@router.get("/dream/status")
async def dream_status(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner", "scorer", "verifier"})
    scheduler = _dream_scheduler(request, tenant)
    _feed_dream_scheduler(request, tenant, scheduler)
    return scheduler.status()


@router.post("/dream/trigger")
async def dream_trigger(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner"})
    scheduler = _dream_scheduler(request, tenant)
    _feed_dream_scheduler(request, tenant, scheduler)
    result = scheduler.trigger()
    _ack_dream_events(request, tenant, scheduler.worker.last_processed_event_ids)
    return result


@router.get("/dream/patterns")
async def dream_patterns(request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    require_role(request, {"owner", "scorer", "verifier"})
    scheduler = _dream_scheduler(request, tenant)
    return {"tenant_id": tenant, "items": list(scheduler.worker.patterns),
            "count": len(scheduler.worker.patterns)}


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
