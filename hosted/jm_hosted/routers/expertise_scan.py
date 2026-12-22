"""Owner-scoped scan reservations and short-lived, encrypted candidate previews."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query


from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id
from jm_hosted.contracts import IdempotencyKey
from jm_hosted.db.models import expertise_scans as scans
from jm_hosted.middleware.body import BodyReader
from jm_hosted.models import Wire, Unit
from jm_hosted.middleware.errors import RateLimited
from jm_hosted.routers.entities import _cursor, _next_cursor
from jm_hosted.routers.expertise_policy import access
from jm_hosted.routers.transfer import lookup, snapshot
from jm_hosted import expertise as ex
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring import expertise_extraction as extraction
from jm_hosted.scoring.expertise_geometry import Calibration, geometry_version, probe
from jm_hosted.storage.expertise_intake import Intake, digest, transaction
from jm_hosted.storage.expertise_visibility import (
    check_hint_visibility,
    configured_bundle,
)
from jm_hosted.timing import server_now

router = APIRouter(prefix="/spaces/{space_id}/expertise", tags=["Expertise"])
PROVIDER_SECONDS = 3.0


class Candidate(Wire):
    candidate_id: UUID
    locator: int
    entity_id: UUID | None
    category: str | None
    confidence: Unit
    eligibility: str | None
    field_reason: str | None
    factors: dict[str, Unit]
    distance: float | None
    radius: float | None
    reason: str
    actionable: bool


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
    if source.extractor == "provider-v1" and (
        not policy.external_extraction or bundle is None
    ):
        raise HTTPException(
            403, "External extraction requires consent and approved calibration"
        )
    return bundle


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


async def extract(
    source: extraction.ScanInput,
    units: list[extraction.Row | extraction.Turn],
    factors: list[str],
    bundle: extraction.Bundle | None,
    provider: extraction.Provider | None,
) -> list[extraction.UnitInput]:
    names = {f.casefold() for f in factors} | set(bundle.aliases if bundle else {})
    inputs = [extraction.evidence(unit, names) for unit in units]
    if source.extractor == "deterministic-v1":
        return inputs
    if (
        not bundle
        or not provider
        or not bundle.provider_region
        or provider.region != bundle.provider_region
        or bundle.provider_retention_days != 0
        or provider.retention_days != 0
    ):
        raise HTTPException(403, "Provider is not approved")
    # A provider may abstain, but cannot repair ambiguous or out-of-range source
    # evidence by returning just one of the conflicting fields.
    validated = []
    for unit in inputs:
        values, reason = extraction.normalize(unit, factors, bundle.aliases)
        validated.append(
            unit
            if values
            else extraction.UnitInput(unit.binding, (), unit.reason or reason)
        )
    redacted = tuple(unit.fields for unit in validated)
    try:
        result = await asyncio.wait_for(provider.extract(redacted), PROVIDER_SECONDS)
        if len(result) != len(inputs):
            raise ValueError
        checked = []
        for unit, fields in zip(validated, result, strict=True):
            if (
                not isinstance(fields, tuple)
                or len(fields) > len(unit.fields)
                or any(f not in unit.fields for f in fields)
            ):
                raise ValueError
            checked.append(extraction.UnitInput(unit.binding, fields, unit.reason))
        return checked
    except Exception:
        raise HTTPException(
            503, "Extraction unavailable", headers={"Retry-After": "15"}
        ) from None


async def report(
    tx: Intake,
    source: extraction.ScanInput,
    units: list[extraction.UnitInput],
    bundle: extraction.Bundle | None,
    row: dict[str, Any],
) -> dict[str, Any]:
    cfg = tx.space.config
    items: list[dict[str, Any]] = []
    calibrated: dict[str, float] = (
        {k: v for k, v in bundle.confidence.items()} if bundle else {}
    )
    for index, unit in enumerate(units):
        factors, feature = extraction.normalize(
            unit, cfg.factors, bundle.aliases if bundle else {}
        )
        eid, cat = unit.binding.entity_id, unit.binding.category
        detail = unit.reason or (feature if not factors else None)
        if not eid or cat not in cfg.categories:
            detail = "ambiguous_entity"

        confidence = calibrated.get(feature, 0.0) if not detail else 0.0
        items.append(
            dict(
                candidate_id=str(uuid4()),
                locator=index,
                entity_id=str(eid) if eid else None,
                category=cat if cat in cfg.categories else None,
                confidence=confidence,
                field_reason=detail,
                factors=factors,
                distance=None,
                radius=None,
                eligibility=None,
            )
        )
    mean = sum(i["confidence"] for i in items) / len(items)
    counts: Counter[str] = Counter()
    for item in items:
        cat = item["category"]
        reason = item["field_reason"]
        if bundle and mean < tx.policy.confidence_floor:
            reason = "source_quality"
        if not reason:
            evidence = await tx.evidence(UUID(item["entity_id"]))
            state = evidence.state if evidence else "unregistered"
            item["eligibility"] = state
            if state != "cold":
                reason = {
                    "established": "established_entity",
                    "unregistered": "ambiguous_entity",
                }.get(state, state)
        if not reason and (bundle is None or cat not in bundle.radius):
            reason = "uncalibrated"
        if not reason and item["confidence"] < tx.policy.confidence_floor:
            reason = "low_confidence"
        if not reason and bundle:
            try:
                key = await tx.snapshot_key(
                    UUID(item["entity_id"]), cat, item["factors"]
                )
            except HTTPException as exc:
                if exc.status_code != 422:
                    raise
                key = None
            if key is None:
                reason = "factor_map_conflict"
            else:
                cal = Calibration(
                    geometry_version(tx.space, tx.tenant, cat),
                    bundle.radius[cat],
                    bundle.version,
                )
                preview = await probe(
                    tx.session,
                    tx.request,
                    tx.tenant,
                    tx.space,
                    cat,
                    item["factors"],
                    cal,
                )
                item.update(
                    snapshot=key[0],
                    dependencies=key[1],
                    radius=cal.radius,
                    distance=preview.distance,
                    ranked=[r.model_dump(mode="json") for r in preview.ranked],
                )
                reason = "eligible" if preview.admitted else "outside_radius"
        item["reason"] = reason
        counts[reason] += 1
    return dict(
        scan_id=row["id"],
        expires_at=row["expires_at"].isoformat(),
        policy_version=tx.policy.revision,
        scorer_revision=tx.space.revision,
        extractor_version=source.extractor,
        source_kind=source.source_kind,
        source_ref=str(source.source_ref),
        source_version=source.source_version,
        input_kind=source.input.kind,
        calibration_version=bundle.version if bundle else None,
        calibration_digest=digest(bundle.model_dump()) if bundle else None,
        segments_total=len(items),
        eligible_segments=counts["eligible"],
        eligible_entities=len(
            {i["entity_id"] for i in items if i["reason"] == "eligible"}
        ),
        distinct_subjects=len({i["entity_id"] for i in items if i["entity_id"]}),
        ingested=0,
        mean_confidence=mean,
        reason_counts=dict(counts),
        items=items,
    )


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


# The schema has its own resource ID so its local $defs resolve inside OpenAPI.
INPUT_SCHEMA = {
    "$id": "urn:jm:expertise:scan:v1",
    **extraction.ScanInput.model_json_schema(),
}


@router.post(
    "/scan",
    response_model=ScanPage,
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
) -> dict[str, Any]:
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
    fingerprint = digest(source.model_dump(mode="json"))
    async with transaction(request, tenant, space_id) as tx:
        bundle = approved(tx, source)
        saved = await tx.first(scans, request_key=str(idempotency_key))
        if saved:
            if saved["digest"] != fingerprint:
                raise HTTPException(409, "Conflicting scan replay")
            return await page(tx, unpack(tx, saved), 100, None)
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
        )
        await tx.put(scans, row)
        revision = tx.policy.revision
        factors = tx.space.config.factors
    try:
        inputs = await extract(
            source,
            units,
            factors,
            bundle,
            getattr(request.app.state, "expertise_provider", None),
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
            data = await report(reader, source, inputs, bundle, row)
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
            if tx.space.revision != data["scorer_revision"]:
                raise HTTPException(409, "Scorer changed during scan")
            await tx.put(
                scans,
                {
                    **row,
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


@router.get("/scans/{scan_id}", response_model=ScanPage)
async def preview(
    space_id: UUID,
    scan_id: UUID,
    request: Request,
    tenant: str = Depends(tenant_id),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
) -> dict[str, Any]:
    """Read a page of a live, tenant-scoped preview."""
    async with transaction(request, tenant, space_id) as tx:
        row = await tx.first(scans, id=str(scan_id))
        if not row:
            raise HTTPException(404, "Scan not found")
        return await page(tx, unpack(tx, row), limit, cursor)
