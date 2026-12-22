"""Live eligibility of a scan candidate or retained hint inside its scoped transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError

from jm_hosted.db.models import expertise_scans, extractor_registrations
from jm_hosted.safety.entity_keys import open_sealed
from jm_hosted.scoring import expertise_extraction as extraction
from jm_hosted.storage.expertise_intake import Intake, digest


@dataclass(frozen=True)
class HintVisibility:
    status: Literal[
        "visible", "graduated", "calibration_stale", "schema_changed", "ineligible"
    ]
    qualifying_count: int = 0
    dependencies: tuple[str, ...] = ()


def configured_bundle(tx: Intake) -> extraction.Bundle | None:
    raw = tx.request.app.state.settings.jm_expertise_calibrations.get(
        str(tx.policy.calibration_id)
    )
    try:
        return extraction.Bundle.model_validate(raw) if raw else None
    except ValidationError:
        raise HTTPException(503, "Invalid calibration configuration") from None


def content(tx: Intake, row: dict[str, Any]) -> dict[str, Any]:
    return open_sealed(row["payload"], tx.tenant, "expertise.hint:" + row["id"])


async def check_hint_visibility(
    store: Intake,
    space_id: UUID,
    entity_id: UUID,
    scan_calibration_version: str | None,
    *,
    provenance: dict[str, Any],
    candidate: dict[str, Any],
    source_kind: str,
) -> HintVisibility:
    """Compare the original calibration, schema and subject binding under the caller's lock."""
    if space_id != store.space.id or str(entity_id) != candidate["entity_id"]:
        raise HTTPException(404, "Candidate not found")
    evidence = await store.evidence(entity_id)
    if evidence and evidence.graduated:
        return HintVisibility("graduated")
    if not evidence or not evidence.is_cold:
        return HintVisibility("ineligible")
    cfg = store.space.config
    if (
        candidate["category"] not in cfg.categories
        or set(candidate["factors"]) != set(cfg.factors)
        or provenance["scorer_revision"] != store.space.revision
    ):
        return HintVisibility("schema_changed")
    bundle = configured_bundle(store)
    if (
        bundle is None
        or scan_calibration_version != bundle.version
        or provenance.get("calibration_digest") != digest(bundle.calibration_record())
        or provenance["policy_version"] != store.policy.revision
        or not bundle.matches(
            store.tenant,
            store.space,
            source_kind,
            provenance["input_kind"],
            provenance["extractor_version"],
        )
    ):
        return HintVisibility("calibration_stale")
    if bundle.registration_id is not None:
        registration = await store.first(extractor_registrations, id=str(bundle.registration_id), enabled=True)
        if not registration or registration["revision"] != bundle.registration_revision:
            return HintVisibility("calibration_stale")
    try:
        snapshot = await store.snapshot_key(
            entity_id, candidate["category"], candidate["factors"]
        )
    except HTTPException as exc:
        if exc.status_code not in (404, 409, 422):
            raise
        snapshot = None
    if not snapshot or snapshot[0] != candidate.get("snapshot"):
        return HintVisibility("schema_changed")
    return HintVisibility("visible", evidence.qualifying_count, tuple(snapshot[1]))


async def stored_visibility(
    tx: Intake, row: dict[str, Any], data: dict[str, Any], now: datetime
) -> HintVisibility | None:
    """None denotes an expired receipt. Recover earlier S4 provenance from its retained scan."""
    expiry = row["expires_at"]
    if not expiry.tzinfo:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= now:
        return None
    provenance = data["provenance"]
    if "issued_at" not in data:
        scan = await tx.first(expertise_scans, id=data["response"]["scan_id"])
        if not scan or scan["status"] != "ready" or not scan["payload"]:
            return HintVisibility("calibration_stale")
        source = open_sealed(scan["payload"], tx.tenant, "expertise.scan:" + scan["id"])
        provenance["calibration_digest"] = source["calibration_digest"]
        data["issued_at"] = (
            expiry - timedelta(days=tx.policy.retention_days)
        ).isoformat()
    return await check_hint_visibility(
        tx,
        tx.space.id,
        UUID(row["entity_id"]),
        provenance["calibration_version"],
        provenance=provenance,
        candidate=data["candidate"],
        source_kind=data["response"]["source_kind"],
    )
