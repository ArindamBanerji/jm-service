"""Human outcome review for isolated SHADOW receipts."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import access_plan, gate, gated
from jm_hosted.auth import tenant_id
from jm_hosted.expertise import issuer
from jm_hosted.conservation import partitions
from jm_hosted.db.models import expertise_hints, expertise_reviews
from jm_hosted.models import Ranked, Verification, VerifyIn, Wire
from jm_hosted.routers.entities import _cursor, _next_cursor
from jm_hosted.storage.expertise_visibility import content, stored_visibility
from jm_hosted.routers.transfer import gates
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring.evidence import resolve_evidence
from jm_hosted.scoring.oracle import Decision, adjudicate
from jm_hosted.storage.expertise_intake import Intake, digest, transaction
from jm_hosted.timing import normalize_timestamp, server_now

router = APIRouter(dependencies=[Depends(gated("scavenging"))], prefix="/spaces/{space_id}/expertise", tags=["Expertise"])


class Hint(Wire):
    receipt_id: UUID
    reference_id: str
    entity_id: UUID
    category: str
    origin: Literal["hint"] = "hint"
    source_kind: str
    source_ref: UUID
    source_version: int
    locator: int
    extraction_confidence: float
    scorer_revision: int
    ranked: list[Ranked]
    recommended_action: str
    reviewed_action: str | None
    evidence_source: str | None
    review_state: Literal["pending", "verified", "rejected"]
    eligibility: Literal["cold", "approaching_graduation"]
    verified_primary: int
    graduation_threshold: int
    advisory_weight: float
    proximity_score: float
    scored_at: datetime
    evidence_policy: str


class Hints(Wire):
    items: list[Hint]
    next_cursor: str | None


def outcome(tx: Intake, row: dict[str, Any]) -> Verification:
    saved = open_sealed(row["payload"], tx.tenant, "expertise.review:" + row["id"])
    return Verification.model_validate(saved["response"])


def issued_at(data: dict[str, Any]) -> datetime:
    return normalize_timestamp(data["issued_at"])


async def verify_hint(
    request: Request, tenant: str, sid: UUID, payload: VerifyIn
) -> Verification:
    """Serialize review with admission, graduation and erasure. Keep replay entirely in hint storage."""
    gate.require(access_plan(request), "scavenging")
    async with transaction(request, tenant, sid, review=True) as tx:
        rid = str(payload.receipt_id)
        row = await tx.first(expertise_hints, id=rid)
        if not row:
            raise HTTPException(404, "Receipt not found")
        data = content(tx, row)
        visibility = await stored_visibility(tx, row, data, server_now())
        if visibility is None or visibility.status not in ("visible", "graduated"):
            raise HTTPException(409, "Hint is no longer active")
        score, candidate = data["response"]["score"], data["candidate"]
        if tx.session is not None:
            await partitions.actor(
                tx.session,
                tenant,
                str(sid),
                getattr(request.state, "key_id", None),
                None,
                score["category"],
                enabled=request.app.state.settings.jm_v3_agents,
                verify=True,
            )
        if score["category"] not in tx.space.config.categories:
            raise HTTPException(409, "Hint category is no longer active")
        if payload.executed_action not in tx.space.config.actions:
            raise HTTPException(422, "Unknown action")
        if payload.factors is not None and payload.factors != candidate["factors"]:
            raise HTTPException(409, "Factors differ from issued hint")
        decision = Decision(
            tenant=tenant,
            space_id=sid,
            receipt_id=payload.receipt_id,
            reference_id=rid,
            scored_at=issued_at(data),
            category=score["category"],
            factors=tuple(candidate["factors"][f] for f in tx.space.config.factors)
            if visibility.status == "visible"
            else (),
            recommended_action=score["action"],
            cold_action=score["action"],
            confidence=score["confidence"],
            entity_id=UUID(row["entity_id"]),
        )
        evidence, basis = resolve_evidence(
            request,
            decision,
            tx.space.config.oracle_policy,
            payload,
            tx.space.evidence_policy,
        )
        if evidence.observed_at != payload.observed_at:
            raise HTTPException(422, "Observation time differs from trusted evidence")
        try:
            verdict, action = adjudicate(
                decision, evidence, payload.executed_action, server_now()
            )
        except ValueError:
            raise HTTPException(422, "Evidence is not valid for this receipt") from None
        if visibility.status == "graduated":
            gate_snapshot = await gates(tx.session, request, tenant, tx.space)
            return Verification(
                receipt_id=payload.receipt_id,
                evidence_id=payload.evidence_id,
                verdict="NO_LABEL",
                resolved_action=None,
                learned=False,
                gate=next(
                    c for c in gate_snapshot.categories if c.category == decision.category
                ),
                revision=tx.space.revision,
                evidence_source=basis,
            )
        fingerprint = digest(
            [
                payload.model_dump(mode="json", exclude={"signed_evidence"}),
                basis,
                evidence.state,
                action,
            ]
        )
        evidence_key = digest([rid, payload.evidence_id])
        prior = await tx.first(
            expertise_reviews, receipt_id=rid, evidence_key=evidence_key
        )
        if prior:
            if prior["request_digest"] != fingerprint:
                raise HTTPException(409, "Conflicting evidence replay")
            return outcome(tx, prior)
        if await tx.first(expertise_reviews, receipt_id=rid, final_slot="final"):
            raise HTTPException(409, "Final judgment already exists")
        gate_snapshot = await gates(tx.session, request, tenant, tx.space)
        response = Verification(
            receipt_id=payload.receipt_id,
            evidence_id=payload.evidence_id,
            verdict=verdict,
            resolved_action=action,
            gate=next(c for c in gate_snapshot.categories if c.category == decision.category),
            learned=False,
            revision=tx.space.revision,
            evidence_source=basis,
        )
        review_id = str(uuid4())
        audit = dict(
            response=response.model_dump(mode="json"),
            observed_at=payload.observed_at.isoformat(),
            executed_action=payload.executed_action,
            reviewed_by=issuer(request, tenant),
        )
        await tx.put(
            expertise_reviews,
            dict(
                id=review_id,
                receipt_id=rid,
                evidence_key=evidence_key,
                request_digest=fingerprint,
                final_slot=None if verdict == "NO_LABEL" else "final",
                payload=seal(audit, tenant, "expertise.review:" + review_id),
            ),
        )
        return response


@router.get("/hints", response_model=Hints)
async def hints(
    space_id: UUID,
    request: Request,
    tenant: str = Depends(tenant_id),
    entity_id: UUID | None = None,
    state: Literal["pending", "reviewed"] = "pending",
    origin: Literal["hint"] = "hint",
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
) -> Hints:
    """List eligible human review material or separately requested outcome-reviewed advice."""
    scope = f"expertise-hints/{space_id}/{entity_id}/{state}/{origin}"
    after = _cursor(request, cursor, tenant, scope)
    async with transaction(request, tenant, space_id, review=True) as tx:
        filters = {"entity_id": str(entity_id)} if entity_id else {}
        reviewed = state == "reviewed"
        finals: dict[str, dict[str, Any]] = {}
        if tx.session is None:
            finals = {
                r["receipt_id"]: r
                for r in tx.memory_rows(expertise_reviews, {"final_slot": "final"})
            }
            rows = sorted(
                (
                    r
                    for r in tx.memory_rows(expertise_hints, filters)
                    if (not after or r["id"] > after)
                    and (r["id"] in finals) == reviewed
                    and r["expires_at"] > server_now()
                ),
                key=lambda r: r["id"],
            )[: limit + 1]
        else:
            h, v = expertise_hints, expertise_reviews
            join = h.outerjoin(
                v, (h.c.id == v.c.receipt_id) & (v.c.final_slot == "final")
            )
            query = (
                select(
                    h, v.c.id.label("review_id"), v.c.payload.label("review_payload")
                )
                .select_from(join)
                .where(
                    h.c.tenant_id == tenant,
                    h.c.space_id == str(space_id),
                    h.c.expires_at > server_now(),
                    v.c.id.is_not(None) if reviewed else v.c.id.is_(None),
                )
            )
            if entity_id:
                query = query.where(h.c.entity_id == str(entity_id))
            if after:
                query = query.where(h.c.id > after)
            rows = [
                dict(r)
                for r in (
                    await tx.session.execute(query.order_by(h.c.id).limit(limit + 1))
                ).mappings()
            ]
            if reviewed:
                finals = {
                    r["id"]: {"id": r["review_id"], "payload": r["review_payload"]}
                    for r in rows
                }
        items = []
        threshold = tx.policy.graduation_threshold
        for row in rows[:limit]:
            data = content(tx, row)
            visibility = await stored_visibility(tx, row, data, server_now())
            if visibility is None or visibility.status != "visible":
                continue
            n = visibility.qualifying_count
            final = finals.get(row["id"])
            review = outcome(tx, final) if final else None
            score, prov, c = (
                data["response"]["score"],
                data["provenance"],
                data["candidate"],
            )
            items.append(
                Hint(
                    receipt_id=row["id"],
                    reference_id=row["id"],
                    entity_id=row["entity_id"],
                    category=c["category"],
                    source_kind=data["response"]["source_kind"],
                    source_ref=prov["source_ref"],
                    source_version=prov["source_version"],
                    locator=c["locator"],
                    extraction_confidence=c["confidence"],
                    scorer_revision=score["revision"],
                    ranked=score["ranked"],
                    recommended_action=score["action"],
                    reviewed_action=review.resolved_action if review else None,
                    evidence_source=review.evidence_source if review else None,
                    scored_at=issued_at(data),
                    review_state=(
                        "verified" if review.verdict == "CONFIRM" else "rejected"
                    )
                    if review
                    else "pending",
                    eligibility="approaching_graduation"
                    if n == threshold - 1
                    else "cold",
                    verified_primary=n,
                    graduation_threshold=threshold,
                    advisory_weight=max(0.0, 1 - n / threshold),
                    proximity_score=max(0.0, 1 - c["distance"] / c["radius"])
                    if c["radius"] > 0
                    else float(c["distance"] == 0),
                    evidence_policy=tx.space.evidence_policy,
                )
            )
        next_token = (
            _next_cursor(request, tenant, scope, rows[limit - 1]["id"])
            if len(rows) > limit
            else None
        )
        return Hints(items=items, next_cursor=next_token)
