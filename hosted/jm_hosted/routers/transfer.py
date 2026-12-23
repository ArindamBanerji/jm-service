"""Donor-facing planning and outgoing history for the existing transfer transaction."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted import policy
from jm_hosted.timing import normalize_timestamp, parse_timestamp
from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gated
from jm_hosted.auth import tenant_id
from jm_hosted.db.models import decisions, graduation_ledger, observations, spaces
from jm_hosted.models import GateView, Space
from jm_hosted.routers.gate import get_gate
from jm_hosted.scoring.epochs import active_epoch
from jm_hosted.scoring.transfer import TransferPolicy, db_evidence_boundary, memory_gate_decisions, transfer_history, transfer_log
from jm_hosted.scoring.transfer_analytics import TrajectoryEvent, compute_shadow_estimate, factor_coverage
from jm_hosted.storage import flows

router = APIRouter(dependencies=[Depends(gated("transfer"))], tags=["Transfer"])
MINIMUM = 50


@asynccontextmanager
async def snapshot(request: Request) -> AsyncIterator[AsyncSession | None]:
    if request.app.state.store is None:
        with request.app.state.write_lock:
            yield None
    else:
        async with request.app.state.store.sessions() as session:
            await flows._begin_gate_snapshot(session)
            yield session


async def lookup(session: AsyncSession | None, request: Request, tenant: str, sid: UUID,
                 *, target: bool = False) -> Space | None:
    if session is None:
        space: Space | None = request.app.state.spaces.get((tenant, sid))
        if space is None and target and any(key == sid for _, key in request.app.state.spaces):
            raise HTTPException(403, "Target belongs to another tenant")
        return space
    row = (await session.execute(select(spaces.c.id, spaces.c.tenant_id, spaces.c.config, spaces.c.revision,
        spaces.c.evidence_policy, spaces.c.effective_from, spaces.c.effective_until).where(
            spaces.c.id == str(sid), spaces.c.deleted_at.is_(None)))).mappings().first()
    if row is not None and str(row["tenant_id"]) == tenant:
        return policy.space_from_row(dict(row))
    if row is not None and target:
        raise HTTPException(403, "Target belongs to another tenant")
    return None


async def gates(session: AsyncSession | None, request: Request, tenant: str, space: Space) -> GateView:
    if session is None:
        return await get_gate(space.id, request, tenant)
    return await flows._space_gate(session, tenant, space, request)


async def evidence_counts(session: AsyncSession | None, request: Request, tenant: str, space: Space) -> tuple[int, int, int]:
    """Issued lifetime (overwrite guard), final and confirmed since the evidence reset."""
    if session is None:
        scoped = memory_gate_decisions(request.app.state, tenant, space.id)
        finals = [request.app.state.finals.get(d.receipt_id) for d in scoped]
        issued = sum(d.tenant == tenant and d.space_id == space.id for d in request.app.state.decisions.values())
        return issued, sum(v in ("CONFIRM", "OVERRIDE") for v in finals), finals.count("CONFIRM")
    scope = [decisions.c.tenant_id == tenant, decisions.c.space_id == str(space.id)]
    issued = await session.scalar(select(func.count()).select_from(decisions).where(*scope))
    boundary = await db_evidence_boundary(session, tenant, space.id)
    if boundary is not None:
        scope.append(decisions.c.scored_at > boundary)
    epoch = await active_epoch(session, str(space.id))
    if epoch:
        scope.append(decisions.c.epoch == epoch["epoch"])
    rows = await session.execute(select(observations.c.verdict, func.count()).select_from(decisions)
        .join(observations, decisions.c.receipt_id == observations.c.receipt_id)
        .where(*scope, observations.c.verdict.in_(("CONFIRM", "OVERRIDE"))).group_by(observations.c.verdict))
    counts = {verdict: count for verdict, count in rows}
    return int(issued or 0), sum(counts.values()), counts.get("CONFIRM", 0)


async def donor_stats(session: AsyncSession | None, request: Request, tenant: str, space: Space) -> dict[str, Any]:
    view = await gates(session, request, tenant, space)
    _, verified, confirmed = await evidence_counts(session, request, tenant, space)
    cfg = space.config
    return dict(space_id=space.id, space_name=cfg.name, verified_count=verified,
        accuracy=confirmed / verified if verified else None,
        categories=[dict(name=g.category, gate_status=g.status, verified_count=g.verified, q=g.q, signal=g.signal)
                    for g in view.categories],
        centroid_count=len(cfg.categories) * len(cfg.actions) * cfg.prototype_slots, factor_count=len(cfg.factors),
        recommended_minimum=MINIMUM, transfer_ready=verified >= MINIMUM and any(g.status == "OPEN" for g in view.categories))


async def shadow_estimate(session: AsyncSession | None, request: Request, tenant: str, sid: UUID) -> int | None:
    """Count receipts issued by the first recorded OPEN, even for delayed verification."""
    if session is None:
        state = request.app.state
        if (tenant, sid) in state.first_gate_openings:
            return int(state.first_gate_openings[tenant, sid])
        if (tenant, sid) in state.scorer_resets:
            return None
        receipts = {d.receipt_id: d for d in state.decisions.values() if d.tenant == tenant and d.space_id == sid}
        opened = [o["at"] for (rid, _), o in state.observations.items()
                  if rid in receipts and o["response"].gate.status == "OPEN"]
        ledger = state.graduation_ledgers.get((tenant, sid))
        if ledger:
            opened.extend(r.timestamp for r in ledger.records if r.evidence_snapshot.get("conservation_check") == "OPEN")
        if not opened:
            return None
        first = min(opened)
        stamps = [d.scored_at for d in receipts.values() if d.scored_at <= first]
    else:
        ordinal = await session.scalar(select(spaces.c.first_gate_open_decisions).where(
            spaces.c.id == str(sid), spaces.c.tenant_id == tenant))
        if ordinal is not None:
            return int(ordinal) or None
        # NULL identifies spaces created before ordinal capture. Reconstruct
        # their trajectory using recorded server timestamps.
        # An OPEN recorded during scoring can precede a later verify. Both
        # sources contain the actual gate outcome, including forced closures.
        observed = select(observations.c.verified_at.label("at")).select_from(observations).join(
            decisions, decisions.c.receipt_id == observations.c.receipt_id).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == str(sid),
            observations.c.response["gate"]["status"].as_string() == "OPEN")
        transitions = select(graduation_ledger.c.timestamp.label("at")).where(
            graduation_ledger.c.tenant_id == tenant, graduation_ledger.c.space_id == str(sid),
            graduation_ledger.c.evidence_json["conservation_check"].as_string() == "OPEN")
        events = observed.union_all(transitions).subquery()
        first = await session.scalar(select(func.min(events.c.at)))
        if first is None:
            return None
        stamps = list(await session.scalars(select(decisions.c.scored_at).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == str(sid), decisions.c.scored_at <= first)))
    timeline = [TrajectoryEvent(stamp, "issued") for stamp in stamps]
    timeline.append(TrajectoryEvent(first, "OPEN"))
    return compute_shadow_estimate(timeline)


@router.get("/spaces/{space_id}/transfer/readiness")
async def readiness(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    async with snapshot(request) as session:
        space = await lookup(session, request, tenant, space_id)
        if space is None:
            raise HTTPException(404, "Space not found")
        return await donor_stats(session, request, tenant, space)


@router.get("/spaces/{space_id}/transfer/preview")
async def preview(space_id: UUID, target: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    async with snapshot(request) as session:
        donor = await lookup(session, request, tenant, space_id)
        if donor is None:
            raise HTTPException(404, "Space not found")
        if space_id == target:
            raise HTTPException(422, "Choose a different recipient space")
        recipient = await lookup(session, request, tenant, target, target=True)
        if recipient is None:
            raise HTTPException(404, "Target space not found")
        compatibility = TransferPolicy.validate_compatibility(donor.config, recipient.config)
        issued, verified, _ = await evidence_counts(session, request, tenant, recipient)
        view = await gates(session, request, tenant, recipient)
        cfg = recipient.config
        return dict(donor=await donor_stats(session, request, tenant, donor),
            target=dict(space_id=target, space_name=cfg.name, current_verified_count=verified,
                        current_decision_count=issued, current_gate_status={g.category: g.status for g in view.categories}),
            compatible=compatibility.compatible, reasons=list(compatibility.reasons), warnings=list(compatibility.warnings),
            will_transfer=dict(centroid_count=len(cfg.categories) * len(cfg.actions) * cfg.prototype_slots if compatibility.compatible else 0,
                factor_coverage=factor_coverage(cfg.categories, cfg.actions, cfg.factors, cfg.prototype_slots) if compatibility.compatible else {},
                categories_with_centroids=cfg.categories if compatibility.compatible else []),
            estimated_shadow_decisions=await shadow_estimate(session, request, tenant, space_id))


def transfer_timestamp(value: datetime | str) -> str:
    """Serialize SQLite UTC columns and historical in-memory ISO timestamps consistently."""
    if isinstance(value, str):
        instant = parse_timestamp(value, assume_utc=True)
    else:
        instant = normalize_timestamp(value if value.tzinfo else value.replace(tzinfo=timezone.utc))
    return instant.isoformat().replace("+00:00", "Z")


async def received(session: AsyncSession | None, request: Request, tenant: str, space_id: UUID,
                   limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    """Page incoming transfers, preserving lifetime count and IDs used for reverts."""
    if session is None:
        history = getattr(request.app.state, "transfer_history", {}).get((tenant, space_id), [])
        count = len(history)
        end = max(0, count - offset)
        items = [{k: v for k, v in row.items() if k not in {"pre_state", "package"}}
                 for row in reversed(history[max(0, end-limit):end])]
    else:
        c = transfer_history.c
        scope = (c.tenant_id == tenant, c.recipient_space_id == str(space_id))
        count = int(await session.scalar(select(func.count()).select_from(transfer_history).where(*scope)) or 0)
        columns = [col for col in c if col.name not in {"pre_state", "package"}]
        rows = await session.execute(select(*columns).where(*scope).order_by(
            c.created_at.desc(), c.id.desc()).offset(offset).limit(limit))
        items = [dict(row) for row in rows.mappings()]
    for item in items:
        for key in ("created_at", "reverted_at"):
            if item.get(key) is not None:
                item[key] = transfer_timestamp(item[key])
    return items, count


@router.get("/spaces/{space_id}/transfer/history")
async def history(space_id: UUID, request: Request, tenant: str = Depends(tenant_id),
                  limit: Annotated[int, Query(ge=1, le=200)] = 50,
                  offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    """Page incoming and outgoing transfers, newest first, with current recipient gates."""
    async with snapshot(request) as session:
        if await lookup(session, request, tenant, space_id) is None:
            raise HTTPException(404, "Space not found")
        incoming, count = await received(session, request, tenant, space_id, limit, offset)
        if session is None:
            rows = sorted((r for r in request.app.state.transfer_log
                           if r["tenant_id"] == tenant and r["source_space_id"] == str(space_id)),
                          key=lambda r: (r["transferred_at"], r["id"]), reverse=True)[offset:offset+limit+1]
        else:
            rows = list((await session.execute(select(transfer_log).where(transfer_log.c.tenant_id == tenant,
                transfer_log.c.source_space_id == str(space_id)).order_by(
                transfer_log.c.transferred_at.desc(), transfer_log.c.id.desc()).offset(offset).limit(limit+1))).mappings())
        targets: dict[UUID, tuple[str, dict[str, str] | None]] = {}
        transfers = []
        for row in rows[:limit]:
            tid = UUID(str(row["target_space_id"]))
            if tid not in targets:
                space = await lookup(session, request, tenant, tid)
                if space is None:
                    targets[tid] = ("(deleted)", None)
                else:
                    current = await gates(session, request, tenant, space)
                    targets[tid] = (space.config.name, {g.category: g.status for g in current.categories})
            name, states = targets[tid]
            stamp: datetime = row["transferred_at"]
            transfers.append(dict(transfer_id=row["id"], target_space_id=tid, target_space_name=name,
                transferred_at=transfer_timestamp(stamp),
                centroid_count=row["centroid_count"], category_count=row["category_count"],
                factor_coverage=row["factor_coverage"], target_current_gate=states))
        return dict(tenant_id=tenant, space_id=str(space_id), items=incoming, count=count, transfers=transfers,
                    next_offset=offset + limit if len(rows) > limit or count > offset + limit else None)
