"""Owner-scoped scan reservations and short-lived, encrypted candidate previews."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi.responses import JSONResponse
from fastapi import APIRouter, Depends, HTTPException, Query


from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import tenant_id
from jm_hosted.contracts import IdempotencyKey
from jm_hosted.db.models import brain_jobs, expertise_scans as scans
from jm_hosted.middleware.body import BodyReader
from jm_hosted.models import Wire, Unit
from jm_hosted.middleware.errors import RateLimited
from jm_hosted.routers.entities import _cursor, _next_cursor
from jm_hosted.routers.expertise_policy import access
from jm_hosted.routers.transfer import lookup, snapshot
from jm_hosted import expertise as ex
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring import expertise_extraction as extraction
from jm_hosted.scoring.adapter_admission import ValidationPipeline
from jm_hosted.scoring.extractor_adapters import BUILTINS, ExtractorProtocol, scan_adapter
from jm_hosted.scoring.external_adapters import Plugin
from jm_hosted.storage.extractor_registry import ExtractorRegistry, check_external_capacity, reserve_external_call
from jm_hosted.storage.expertise_intake import Intake, digest, transaction
from jm_hosted.storage.expertise_visibility import (
    check_hint_visibility,
    configured_bundle,
)
from jm_hosted.timing import server_now

router = APIRouter(dependencies=[Depends(gated("scavenging"))], prefix="/spaces/{space_id}/expertise", tags=["Expertise"])
PROVIDER_SECONDS = 3.0


class Candidate(Wire):
    candidate_id: UUID
    locator: int
    entity_id: UUID | None
    category: str | None
    confidence: Unit
    uniform_values: bool = False
    eligibility: str | None
    field_reason: str | None
    factors: dict[str, Unit]
    distance: float | None
    radius: float | None
    reason: str
    actionable: bool


class QueuedScan(Wire):
    scan_id: UUID
    status: Literal["queued", "running"]


class ScanPage(Wire):
    """Counts describe eligibility at scan time. Each returned item reflects current actionability."""

    scan_id: UUID
    expires_at: datetime
    policy_version: int
    scorer_revision: int
    extractor_version: extraction.Adapter
    source_kind: extraction.SourceKind
    source_ref: UUID
    source_version: int
    input_kind: str
    calibration_version: str | None
    segments_total: int
    eligible_segments: int
    eligible_entities: int
    distinct_subjects: int
    ingested: int
    mean_confidence: Unit
    reason_counts: dict[str, int]
    items: list[Candidate]
    next_cursor: str | None


class CompletedScan(ScanPage):
    status: Literal["done"]


class FailedScan(Wire):
    scan_id: UUID
    status: Literal["failed"]
    reason: Literal["lease_expired", "extraction_failed", "authorization_changed",
                    "context_changed", "source_unavailable", "extractor_unavailable", "capacity_exhausted"]


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Repeated source field")
    return fields


def approved(tx: Intake, source: extraction.ScanInput) -> extraction.Bundle | None:
    policy = tx.policy
    if source.source_ref not in policy.source_refs:
        raise HTTPException(403, "Source is not enrolled")
    bundle = configured_bundle(tx)
    if bundle and not bundle.compatible(tx.tenant, tx.space, source):
        bundle = None
    if source.extractor not in {*BUILTINS, "deterministic-v1"} and (
        not policy.external_extraction or bundle is None
    ):
        raise HTTPException(
            403, "External extraction requires consent and approved calibration"
        )
    return bundle


async def resolve_adapter(tx: Intake, source: extraction.ScanInput,
                          bundle: extraction.Bundle | None) -> ExtractorProtocol:
    if source.extractor in {*BUILTINS, "deterministic-v1", "provider-v1"}:
        return scan_adapter(source.extractor, getattr(tx.request.app.state, "expertise_provider", None))
    adapter = await ExtractorRegistry(tx).get(source.extractor, tx.tenant)
    if (not isinstance(adapter, Plugin) or not adapter.token or bundle is None
            or str(source.source_ref) not in adapter.source_refs
            or str(bundle.registration_id) != adapter.registration_id
            or bundle.registration_revision != adapter.info.revision
            or not adapter.supports(source.input.kind)
            or adapter.region != bundle.provider_region or bundle.provider_retention_days != 0):
        raise HTTPException(403, "Extractor binding is not approved")
    return adapter


def unpack(tx: Intake, row: dict[str, Any]) -> dict[str, Any]:
    expires = row["expires_at"]
    if not expires.tzinfo:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= server_now() or row["status"] == "expired":
        raise HTTPException(410, "Scan preview expired")
    if row["status"] == "failed":
        raise HTTPException(
            503, "Extraction unavailable", headers={"Retry-After": "15"}
        )
    if row["status"] != "ready":
        raise HTTPException(409, "Scan already in progress")
    return open_sealed(row["payload"], tx.tenant, "expertise.scan:" + row["id"])


async def page(
    tx: Intake,
    data: dict[str, Any],
    limit: int,
    cursor: str | None,
) -> dict[str, Any]:
    request, tenant, sid = tx.request, tx.tenant, tx.space.id
    scope = f"expertise-scan/{sid}/{data['scan_id']}"
    offset = int(_cursor(request, cursor, tenant, scope) or 0)
    items = data["items"][offset : offset + limit]
    more = offset + len(items) < len(data["items"])
    public = []
    for item in items:
        view = {
            k: v
            for k, v in item.items()
            if k not in {"snapshot", "ranked", "dependencies"}
        }
        view["actionable"] = False
        if item["reason"] == "eligible":
            visibility = await check_hint_visibility(
                tx,
                sid,
                UUID(item["entity_id"]),
                data["calibration_version"],
                candidate=item,
                provenance=data,
                source_kind=data["source_kind"],
            )
            view["actionable"] = visibility.status == "visible"
            if not view["actionable"]:
                view.update(
                    reason=visibility.status,
                    eligibility=None,
                    distance=None,
                    radius=None,
                )
                if visibility.status == "graduated":
                    view["eligibility"] = "established"
        public.append(view)
    return {
        **{k: v for k, v in data.items() if k != "calibration_digest"},
        "items": public,
        "next_cursor": _next_cursor(request, tenant, scope, str(offset + len(items)))
        if more
        else None,
    }


async def prepare_preview(
    request: Request, tenant: str, space_id: UUID, source: extraction.ScanInput,
    units: list[extraction.Row | extraction.Turn], factors: list[str], revision: int,
    bundle: extraction.Bundle | None, row: dict[str, Any], adapter: ExtractorProtocol | None = None,
) -> dict[str, Any]:
    """Run the same extraction and detached admission for inline and leased scans."""
    if adapter is None:
        adapter = scan_adapter(source.extractor, getattr(request.app.state, "expertise_provider", None))
    inputs = await ValidationPipeline.extract(
        adapter, source,
        units,
        factors,
        bundle,
        PROVIDER_SECONDS,
    )
    async with snapshot(request) as session:
        space = await lookup(session, request, tenant, space_id)
        current = (
            ex.memory_policy(request, tenant, space_id)
            if session is None
            else await ex.read_policy(session, tenant, space_id)
        )
        if space is None or current.revision != revision:
            raise HTTPException(409, "Scan configuration changed")
        reader = Intake(request, tenant, space, current, session)
        if approved(reader, source) != bundle:
            raise HTTPException(409, "Scan configuration changed")
        return await ValidationPipeline.admit(reader, source, inputs, bundle, row)


# The schema has its own resource ID so its local $defs resolve inside OpenAPI.
INPUT_SCHEMA = {
    "$id": "urn:jm:expertise:scan:v1",
    **extraction.ScanInput.model_json_schema(),
}


@router.post(
    "/scan",
    response_model=ScanPage,
    responses={202: {"model": QueuedScan}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": INPUT_SCHEMA}},
        }
    },
)
async def scan(
    space_id: UUID,
    request: Request,
    idempotency_key: IdempotencyKey,
    tenant: str = Depends(tenant_id),
) -> dict[str, Any] | JSONResponse:
    """Reserve a bounded attempt before dispatch, then publish normalized evidence only."""
    access(request, tenant)
    raw = await BodyReader.read(request, limit=extraction.MAX_BYTES)
    try:
        source = extraction.ScanInput.model_validate(
            json.loads(raw, object_pairs_hook=unique_fields)
        )
    except (ValueError, RecursionError):
        raise HTTPException(422, "Invalid expertise source fields") from None
    units = extraction.split_units(source)
    if request.app.state.settings.brain_engine_enabled:
        from jm_hosted.brain_scans import submit_scan
        return await submit_scan(request, tenant, space_id, source, idempotency_key)
    fingerprint = digest(source.model_dump(mode="json"))
    async with transaction(request, tenant, space_id, billing=True) as tx:
        bundle = approved(tx, source)
        adapter = await resolve_adapter(tx, source, bundle)
        saved = await tx.first(scans, request_key=str(idempotency_key))
        binding = tx.plugin_binding(source, bundle) if isinstance(adapter, Plugin) else None
        if not saved and binding:
            saved = await tx.plugin_replay(fingerprint, binding, idempotency_key)
        if saved:
            if saved["digest"] != fingerprint:
                raise HTTPException(409, "Conflicting scan replay")
            if (saved["status"] == "pending" and (saved["payload"] or binding)
                    and saved["expires_at"].replace(tzinfo=timezone.utc) > server_now()):
                return JSONResponse({"scan_id": saved["id"], "status": "queued"}, status_code=202,
                                    headers={"Location": request.url.path.rsplit("/", 1)[0] + "/scans/" + saved["id"],
                                             "Retry-After": "2"})
            return await page(tx, unpack(tx, saved), 100, None)
        if isinstance(adapter, Plugin):
            await check_external_capacity(tx, adapter, 2 if adapter.info.kind == "llm" else 1)
        now = server_now()
        if await tx.count(scans, day=now.date()) >= 20:
            raise RateLimited(
                "Daily scan capacity reached",
                86400 - (now.hour * 3600 + now.minute * 60 + now.second),
            )
        row: dict[str, Any] = dict(
            id=str(uuid4()),
            request_key=str(idempotency_key),
            digest=fingerprint,
            day=now.date(),
            expires_at=now + timedelta(minutes=15),
            status="pending",
            payload=None,
            replay_binding=binding,
        )
        await tx.put(scans, row)
        revision = tx.policy.revision
        factors = tx.space.config.factors
    if isinstance(adapter, Plugin):
        async def authorize_dispatch() -> None:
            async with transaction(request, tenant, space_id, billing=True) as current:
                pending = await current.first(scans, id=row["id"])
                if (not pending or pending["status"] != "pending" or row["expires_at"] <= server_now()
                        or current.policy.revision != revision or approved(current, source) != bundle):
                    raise HTTPException(409, "Scan is no longer authorized")
                await resolve_adapter(current, source, bundle)
                await reserve_external_call(current, adapter, pending)

        adapter.authorize_dispatch = authorize_dispatch
    try:
        data = await prepare_preview(request, tenant, space_id, source, units, factors, revision, bundle, row, adapter)
        async with transaction(request, tenant, space_id) as tx:
            pending = await tx.first(scans, id=row["id"])
            if (
                not pending
                or pending["status"] != "pending"
                or row["expires_at"] <= server_now()
            ):
                raise HTTPException(410, "Scan preview expired")
            if revision != tx.policy.revision or approved(tx, source) != bundle:
                raise HTTPException(409, "Scan configuration changed")
            await resolve_adapter(tx, source, bundle)
            if tx.space.revision != data["scorer_revision"]:
                raise HTTPException(409, "Scorer changed during scan")
            await tx.put(
                scans,
                {
                    **pending,
                    "status": "ready",
                    "payload": seal(data, tenant, "expertise.scan:" + row["id"]),
                },
                existing=True,
            )
            return await page(tx, data, 100, None)
    except HTTPException:
        async with transaction(request, tenant, space_id) as tx:
            failed = await tx.first(scans, id=row["id"])
            if failed and failed["status"] == "pending":
                await tx.put(scans, {**failed, "status": "failed"}, existing=True)
        raise


@router.get("/scans/{scan_id}", response_model=ScanPage, responses={202: {"model": QueuedScan}})
async def preview(
    space_id: UUID,
    scan_id: UUID,
    request: Request,
    tenant: str = Depends(tenant_id),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
) -> dict[str, Any] | JSONResponse:
    """Read a page of a live, tenant-scoped preview."""
    async with transaction(request, tenant, space_id) as tx:
        row = await tx.first(scans, id=str(scan_id))
        if not row:
            raise HTTPException(404, "Scan not found")
        if row["status"] == "pending" and row["expires_at"].replace(tzinfo=timezone.utc) > server_now():
            if not request.app.state.settings.brain_engine_enabled:
                if not row["payload"]:
                    raise HTTPException(409, "Scan already in progress")
                return JSONResponse({"scan_id": str(scan_id), "status": "queued"}, status_code=202,
                                    headers={"Retry-After": "2"})
            job = await tx.first(brain_jobs, id=str(scan_id))
            if job and job["status"] in ("pending", "running"):
                status = "running" if job["status"] == "running" else "queued"
                return JSONResponse({"scan_id": str(scan_id), "status": status}, status_code=202,
                                    headers={"Retry-After": "2"})
        return await page(tx, unpack(tx, row), limit, cursor)

@router.get("/scans/{scan_id}/status", response_model=QueuedScan | CompletedScan | FailedScan)
async def scan_status(space_id: UUID, scan_id: UUID, request: Request,
                      tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    """Poll a tenant-scoped scan without exposing internal jobs or provider errors."""
    async with transaction(request, tenant, space_id) as tx:
        row = await tx.first(scans, id=str(scan_id))
        if not row:
            raise HTTPException(404, "Scan not found")
        if row["expires_at"].replace(tzinfo=timezone.utc) <= server_now() or row["status"] == "expired":
            raise HTTPException(410, "Scan preview expired")
        if row["status"] == "ready":
            result = await page(tx, unpack(tx, row), 100, None)
            return {"status": "done", **result}
        if not request.app.state.settings.brain_engine_enabled:
            if row["status"] == "failed":
                return {"scan_id": str(scan_id), "status": "failed", "reason": "extraction_failed"}
            return {"scan_id": str(scan_id), "status": "queued" if row["payload"] else "running"}
        job = await tx.first(brain_jobs, id=str(scan_id))
        if row["status"] == "failed":
            reason = job["error"] if job else None
            if reason not in {"lease_expired", "authorization_changed", "context_changed",
                              "source_unavailable", "extractor_unavailable", "capacity_exhausted"}:
                reason = "extraction_failed"
            return {"scan_id": str(scan_id), "status": "failed", "reason": reason}
        status = "queued" if job and job["status"] == "pending" else "running"
        return {"scan_id": str(scan_id), "status": status}
