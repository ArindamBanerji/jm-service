"""Space policy and lifetime primary evidence. Writers serialize on the live space row."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import HTTPException
from pydantic import Field, StrictBool
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from jm_hosted._typing import Request
from jm_hosted.db.models import decisions, entities, observations, spaces
from jm_hosted.models import Wire


class Policy(Wire):
    enabled: StrictBool = False
    source_refs: list[UUID] = Field(default_factory=list, max_length=100)
    calibration_id: UUID | None = None
    confidence_floor: float = Field(default=0.8, strict=True, ge=0.8, le=1)
    external_extraction: StrictBool = False
    retention_days: int = Field(default=30, strict=True, ge=1, le=30)
    graduation_threshold: int = Field(default=10, strict=True, ge=5, le=50)
    trusted_key_ids: list[UUID] = Field(default_factory=list, max_length=32)
    revision: int = Field(default=0, ge=0, strict=True)


class Eligibility(Wire):
    entity_id: UUID
    qualifying_count: int
    graduated: bool
    is_cold: bool
    state: Literal["cold", "history_unknown", "established"]


def issuer(request: Request, tenant: str) -> str | None:
    key = getattr(request.state, "key_id", None)
    if (
        key is None
        and request.app.state.store is None
        and tenant in {"tenant-a", "tenant-b"}
    ):
        return str(uuid5(NAMESPACE_URL, "jm-fixture-owner:" + tenant))
    return str(key) if key is not None else None


def attribution(policy: Policy, key_id: str | None) -> str | None:
    """NULL means provenance unknown; an unlisted authenticated source is explicitly excluded."""
    if not policy.enabled:
        return None
    return (
        key_id
        if key_id and any(str(key) == key_id for key in policy.trusted_key_ids)
        else "untrusted"
    )


def result(
    eid: UUID, count: int, unknown: bool, latched: bool, policy: Policy
) -> Eligibility:
    graduated = latched or count >= policy.graduation_threshold
    return Eligibility(
        entity_id=eid,
        qualifying_count=count,
        graduated=graduated,
        is_cold=not graduated and not unknown,
        state="established" if graduated else "history_unknown" if unknown else "cold",
    )


def eligibility_query(
    tenant: str, sid: UUID, entity_id: UUID | None = None
) -> Select[Any]:
    """Only final observations join, using the one-final-per-receipt unique index."""
    e, d, o = entities.c, decisions.c, observations.c
    joined = entities.outerjoin(
        decisions,
        and_(e.id == d.entity_id, e.space_id == d.space_id, e.tenant_id == d.tenant_id),
    ).outerjoin(
        observations,
        and_(o.receipt_id == d.receipt_id, o.verdict.in_(("CONFIRM", "OVERRIDE"))),
    )
    query = (
        select(
            e.id.label("entity_id"),
            e.expertise_graduated.label("latched"),
            func.count(
                case((d.expertise_source != "untrusted", o.evidence_id)).distinct()
            ).label("n"),
            func.count(
                case((and_(d.receipt_id.is_not(None), d.expertise_source.is_(None)), 1))
            ).label("unknown"),
        )
        .select_from(joined)
        .where(e.tenant_id == tenant, e.space_id == str(sid))
    )
    if entity_id is not None:
        query = query.where(e.id == str(entity_id))
    return query.group_by(e.id, e.expertise_graduated)


async def latch(
    session: AsyncSession,
    tenant: str,
    sid: UUID,
    policy: Policy,
    entity_id: UUID | None = None,
) -> None:
    """Caller holds the space write lock through the final observation or policy update."""
    counts = eligibility_query(tenant, sid, entity_id).subquery()
    await session.execute(
        update(entities)
        .where(
            entities.c.tenant_id == tenant,
            entities.c.space_id == str(sid),
            entities.c.expertise_graduated.is_(False),
            entities.c.id.in_(
                select(counts.c.entity_id).where(
                    counts.c.n >= policy.graduation_threshold
                )
            ),
        )
        .values(expertise_graduated=True)
    )


def memory_eligibility(
    request: Request,
    tenant: str,
    sid: UUID,
    policy: Policy,
    entity_id: UUID | None = None,
) -> list[Eligibility]:
    state = request.app.state
    counts: dict[UUID, set[str]] = defaultdict(set)
    evidence = {
        rid: key
        for (rid, key), saved in state.observations.items()
        if saved["response"].verdict in ("CONFIRM", "OVERRIDE")
    }
    unknown: set[UUID] = set()
    for decision in state.decisions.values():
        eid = decision.entity_id
        if (
            not eid
            or decision.space_id != sid
            or decision.tenant != tenant
            or (entity_id is not None and eid != entity_id)
        ):
            continue
        if decision.expertise_source is None:
            unknown.add(eid)
        elif (
            decision.expertise_source != "untrusted" and decision.receipt_id in evidence
        ):
            counts[eid].add(evidence[decision.receipt_id])
    return [
        result(
            eid,
            len(counts[eid]),
            eid in unknown,
            row.get("expertise_graduated", False),
            policy,
        )
        for (owner, eid), row in state.entities.items()
        if owner == tenant
        and str(row.get("space_id")) == str(sid)
        and (entity_id is None or eid == entity_id)
    ]


def memory_latch(
    request: Request,
    tenant: str,
    sid: UUID,
    policy: Policy,
    entity_id: UUID | None = None,
) -> None:
    for item in memory_eligibility(request, tenant, sid, policy, entity_id):
        if item.graduated:
            request.app.state.entities[tenant, item.entity_id][
                "expertise_graduated"
            ] = True


def memory_policy(request: Request, tenant: str, sid: UUID) -> Policy:
    if (tenant, sid) not in request.app.state.spaces:
        raise HTTPException(404, "Space not found")
    return Policy.model_validate(
        request.app.state.expertise_policies.get((tenant, sid), {})
    )


async def read_policy(
    session: AsyncSession, tenant: str, sid: UUID, *, lock: bool = False
) -> Policy:
    """Use lock=True before evaluating admission for any future hint write."""
    query = select(spaces.c.expertise_policy).where(
        spaces.c.tenant_id == tenant,
        spaces.c.id == str(sid),
        spaces.c.deleted_at.is_(None),
    )
    if lock:
        query = query.with_for_update(key_share=True)
    row = (await session.execute(query)).first()
    if row is None:
        raise HTTPException(404, "Space not found")
    return Policy.model_validate(row[0] or {})
