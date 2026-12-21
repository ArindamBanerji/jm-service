"""Atomically issue one shadow hint from a stored preview."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, HTTPException

from jm_hosted._typing import Request
from jm_hosted.auth import tenant_id
from jm_hosted.billing.metering import initialize_month, usage_snapshot
from jm_hosted.contracts import IdempotencyKey
from jm_hosted.db.models import (
    expertise_capacity,
    expertise_hints,
    expertise_dependencies,
    expertise_replays,
    expertise_scans,
)
from jm_hosted.middleware.errors import RateLimited
from jm_hosted.models import Ranked, Score, Wire
from jm_hosted.routers.expertise_scan import configured_bundle, unpack
from jm_hosted.safety.entity_keys import open_sealed, seal

from jm_hosted.storage.expertise_intake import Intake, digest, transaction
from jm_hosted.timing import server_now

router = APIRouter(prefix="/spaces/{space_id}/expertise", tags=["Expertise"])


class HintReceipt(Wire):
    receipt_id: UUID
    scan_id: UUID
    candidate_id: UUID
    entity_id: UUID
    origin: Literal["hint"]
    source_kind: str
    review_state: Literal["pending"]
    score: Score
    graduation_threshold: int
    verified_primary: int


class Selection(Wire):
    scan_id: UUID
    candidate_id: UUID


def restored(tx: Intake, hint: dict[str, Any], now: datetime) -> dict[str, Any]:
    expires = hint["expires_at"]
    if not expires.tzinfo:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= now:
        raise HTTPException(410, "Hint expired")
    data = open_sealed(hint["payload"], tx.tenant, "expertise.hint:" + hint["id"])
    return dict(data["response"])


async def bind(tx: Intake, key: UUID, fingerprint: str, rid: str) -> None:
    await tx.put(
        expertise_replays,
        dict(id=str(uuid4()), request_key=str(key), digest=fingerprint, receipt_id=rid),
    )


async def capacity(tx: Intake, eid: str, now: datetime) -> None:
    day = now.date()
    for bucket, maximum in (("space", 100), (eid, 5)):
        row = await tx.first(expertise_capacity, day=day, bucket=bucket)
        used = row["used"] if row else 0
        if used >= maximum:
            raise RateLimited(
                "Daily hint capacity reached",
                86400 - (now.hour * 3600 + now.minute * 60 + now.second),
            )
        await tx.put(
            expertise_capacity,
            dict(
                id=row["id"] if row else str(uuid4()),
                bucket=bucket,
                day=day,
                used=used + 1,
            ),
            existing=row is not None,
        )


@router.post("/ingest", status_code=201, response_model=HintReceipt)
async def ingest(
    space_id: UUID,
    body: Selection,
    request: Request,
    idempotency_key: IdempotencyKey,
    tenant: str = Depends(tenant_id),
) -> dict[str, Any]:
    """Issue or replay an isolated pending hint under the primary graduation lock."""
    fingerprint = digest(body.model_dump(mode="json"))
    async with transaction(request, tenant, space_id, billing=True) as tx:
        now = server_now()
        replay = await tx.first(expertise_replays, request_key=str(idempotency_key))
        if replay:
            if replay["digest"] != fingerprint:
                raise HTTPException(409, "Conflicting hint replay")
            hint = await tx.first(expertise_hints, id=replay["receipt_id"])
            if not hint:
                raise HTTPException(410, "Hint unavailable")
            return restored(tx, hint, now)
        scan = await tx.first(expertise_scans, id=str(body.scan_id))
        if not scan:
            raise HTTPException(404, "Scan not found")
        preview = unpack(tx, scan)
        item = next(
            (
                i
                for i in preview["items"]
                if i["candidate_id"] == str(body.candidate_id)
            ),
            None,
        )
        if not item:
            raise HTTPException(404, "Candidate not found")
        if item["reason"] != "eligible":
            raise HTTPException(422, {"reason": item["reason"]})
        eid = UUID(item["entity_id"])
        category = item["category"]
        identity = digest(
            [
                preview["source_ref"],
                preview["source_version"],
                item["locator"],
                str(eid),
                category,
            ]
        )
        content = digest([preview["source_kind"], item["factors"]])
        prior = await tx.first(expertise_hints, source_identity=identity)
        if prior:
            if prior["content_digest"] != content:
                raise HTTPException(
                    409, "Source content changed; submit a new source version"
                )
            original = restored(tx, prior, now)
            await bind(tx, idempotency_key, fingerprint, prior["id"])
            return original

        bundle = configured_bundle(tx)
        if (
            preview["policy_version"] != tx.policy.revision
            or preview["scorer_revision"] != tx.space.revision
            or not bundle
            or digest(bundle.model_dump()) != preview["calibration_digest"]
            or not bundle.matches(
                tenant,
                tx.space,
                preview["source_kind"],
                preview["input_kind"],
                preview["extractor_version"],
            )
        ):
            raise HTTPException(409, "Configuration changed; rescan source")
        evidence = await tx.evidence(eid)
        if not evidence or not evidence.is_cold:
            raise HTTPException(409, "Entity is no longer eligible; rescan source")
        try:
            snapshot = await tx.snapshot_key(eid, category, item["factors"])
        except HTTPException as error:
            if error.status_code != 422:
                raise
            snapshot = None
        if not snapshot or snapshot[0] != item["snapshot"]:
            raise HTTPException(409, "Entity snapshot changed; rescan source")

        await capacity(tx, str(eid), now)
        # Canonical receipts are UUIDv4. Reserve a disjoint version for advisory receipts.
        rid = uuid5(
            NAMESPACE_URL,
            f"jm:hint:{tenant}:{space_id}:{body.scan_id}:{body.candidate_id}",
        )
        ranked = [Ranked.model_validate(row) for row in item["ranked"]]
        score = Score(
            receipt_id=rid,
            category=category,
            action=ranked[0].action,
            ranked=ranked,
            confidence=ranked[0].probability,
            revision=tx.space.revision,
            tier="SHADOW",
        )
        response = dict(
            receipt_id=str(rid),
            scan_id=str(body.scan_id),
            candidate_id=str(body.candidate_id),
            entity_id=str(eid),
            origin="hint",
            source_kind=preview["source_kind"],
            review_state="pending",
            score=score.model_dump(mode="json"),
            graduation_threshold=tx.policy.graduation_threshold,
            verified_primary=evidence.qualifying_count,
        )
        provenance = {
            k: preview[k]
            for k in (
                "source_ref",
                "source_version",
                "input_kind",
                "policy_version",
                "calibration_version",
                "calibration_digest",
                "extractor_version",
                "scorer_revision",
            )
        }
        payload = seal(
            dict(response=response, provenance=provenance, candidate=item, issued_at=now.isoformat()),
            tenant,
            "expertise.hint:" + str(rid),
        )
        if tx.session is not None:
            plan = await usage_snapshot(tx.session, tenant, now)
            if plan.account_status == "past_due":
                raise HTTPException(402, "Account past due")
            await initialize_month(
                tx.session,
                tenant,
                now,
                plan=plan.plan,
                scored=1,
                decision_limit_exempt=getattr(
                    request.state, "rate_limit_exempt", False
                ),
            )
        await tx.put(
            expertise_hints,
            dict(
                id=str(rid),
                entity_id=str(eid),
                source_identity=identity,
                content_digest=content,
                day=now.date(),
                expires_at=now + timedelta(days=tx.policy.retention_days),
                payload=payload,
            ),
        )
        for peer in snapshot[1]:
            await tx.put(
                expertise_dependencies,
                dict(id=str(uuid4()), receipt_id=str(rid), entity_id=peer),
            )
        await bind(tx, idempotency_key, fingerprint, str(rid))
        if tx.session is None:
            usage = request.app.state.usage_counts
            usage[tenant] = usage.get(tenant, 0) + 1
        return response
