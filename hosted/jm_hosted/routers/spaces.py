"""Tenant-scoped temporary space storage; JM-3 supplies PostgreSQL."""
from __future__ import annotations
from collections.abc import Mapping
from datetime import date, datetime, timezone
from uuid import UUID, uuid4
import asyncio
import logging
from typing import Any, cast
from fastapi import APIRouter, Depends, HTTPException
from jm_hosted._typing import Request
from jm_hosted.billing.feature_gate import gate as feature_gate, access_plan, billing_scope
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import StrictBool
from jm_hosted.auth import tenant_id, require_role
from jm_hosted.billing.tiers import enforce_space_limit
from jm_hosted.db.models import decisions, graduation_ledger, spaces as space_table
from jm_hosted.timing import server_now
from jm_hosted import policy
from jm_hosted.routers.gate import get_gate
from jm_hosted.models import ScorerUpdate, ScorerUpdateResult, PolicyDates, RoutedSpace, Space, SpaceCreate, SpacePage, Wire
from jm_hosted.scoring.scorer_wrapper import build_scorer, tensor
from jm_hosted.scoring.evidence import require_quality_producer
from jm_hosted.scoring.checkpoint import capture, mac
from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.transfer_analytics import factor_coverage
from jm_hosted.scoring.transfer import transfer_log
from jm_hosted.scoring.transfer import (TransferPackage, TransferPolicy,
                                         memory_gate_decisions, restore_scorer, snapshot_scorer, transfer_history)
from jm_hosted.storage import flows
router = APIRouter()


class TransferValidateIn(Wire):
    donor_space_id: UUID
    mapping: dict[str, dict[str, str]] | None = None


class TransferApplyIn(TransferValidateIn):
    confirm_overwrite: StrictBool = False

@router.post("/spaces", response_model=Space, status_code=201)
async def create_space(payload: SpaceCreate, request: Request, tenant: str = Depends(tenant_id)) -> Space:
    return await provision_space(payload, request, tenant)


async def provision_space(payload: SpaceCreate, request: Request, tenant: str, *, session: AsyncSession | None = None) -> Space:
    if payload.effective_from is not None or payload.effective_until is not None:
        feature_gate.require(access_plan(request), "policy_routing")
    if payload.scorer_type == "glvq" or "glvq" in payload.category_scorers.values():
        feature_gate.require(access_plan(request), "glvq")
    if request.app.state.store is not None:
        require_role(request, {"owner"})
    if payload.brain and payload.brain.enabled:
        require_quality_producer(tenant, payload.oracle_policy)
    if any(not v.strip() for v in [payload.name, payload.oracle_policy, *payload.categories, *payload.actions, *payload.factors]):
        raise HTTPException(422, "Blank names are not allowed")
    try:
        scorer = await asyncio.to_thread(build_scorer, payload)
    except ValueError:
        raise HTTPException(422, "Invalid space axes or prior") from None
    if request.app.state.store is not None:
        return await flows.create_space(request.app.state.store, tenant, payload, request, scorer=scorer,
                                        transaction=session)
    store = request.app.state.spaces
    with request.app.state.write_lock:
        new_id = uuid4()
        for (owner, _), existing in store.items():
            if owner == tenant and existing.config.name == payload.name:
                if existing.config == payload:
                    request.state.replay = True
                    return cast(Space, existing)
                policy.check_memory(new_id, payload, [existing])
                raise HTTPException(409, "Space name already has another configuration")
        policy.check_memory(new_id, payload, (item for (owner, _), item in store.items() if owner == tenant))
        enforce_space_limit(access_plan(request), sum(owner == tenant for owner, _ in store), billing_scope(request, tenant))
        space = Space(id=new_id, created_at=server_now(), config=payload, revision=0,
                      evidence_policy=payload.evidence_policy)
        store[tenant, space.id] = space
        return space


@router.put("/spaces/{space_id}", response_model=ScorerUpdateResult, response_model_exclude_none=True)
async def update_scorer(space_id: UUID, payload: ScorerUpdate, request: Request,
                        tenant: str = Depends(tenant_id)) -> ScorerUpdateResult:
    """Select the scorer. Changing its active geometry starts a new evidence window."""
    require_role(request, {"owner"})
    if payload.scorer_type == "glvq":
        feature_gate.require(access_plan(request), "glvq")
    state = request.app.state
    if state.store is not None:
        return await flows.change_scorer(state.store, tenant, space_id, payload, request)
    with state.write_lock:
        space = _memory_space(request, tenant, space_id)
        config, reset = flows.scorer_change(space.config, payload)
        if reset:
            from jm_hosted.scoring.graduation import GraduationLedger
            key = (tenant, space_id)
            scorer = build_scorer(config)
            stamp = server_now()
            for partition_key in list(state.scorers):
                if partition_key[:2] == key and len(partition_key) > 2:
                    del state.scorers[partition_key]
            state.scorers[key] = scorer
            state.scorer_resets[key] = stamp
            logging.getLogger(__name__).info("Scorer changed for %s: %s to %s (K=%s) at %s",
                space_id, space.config.scorer_type, config.scorer_type, config.prototypes_per_category, stamp)
            state.first_gate_openings.pop(key, None)
            state.feedback_engine.reset_scorer(tenant, space_id, scorer, stamp)
            ledger = state.graduation_ledgers.setdefault(key, GraduationLedger())
            for category in config.categories:
                if ledger.current_level(category) == "SHADOW":
                    continue
                ledger.record_transition(tenant, space_id, category, ledger.current_level(category), "SHADOW",
                    {"scorer_type": config.scorer_type, "previous_scorer_type": space.config.scorer_type},
                    "admin_override", timestamp=stamp)
            space.revision += 1
        space.config = config
        return ScorerUpdateResult(**space.model_dump(), warning=flows.RESET_WARNING if reset else None)


def _memory_space(request: Request, tenant: str, space_id: UUID) -> Space:
    space = request.app.state.spaces.get((tenant, space_id))
    if space is None:
        raise HTTPException(404, "Space not found")
    return cast(Space, space)


def _memory_transfer_metrics(request: Request, tenant: str, space_id: UUID, config: SpaceCreate) -> tuple[int, float, dict[str, str]]:
    scoped = memory_gate_decisions(request.app.state, tenant, space_id)
    sources = {receipt: saved["response"].evidence_source
               for (receipt, _), saved in request.app.state.observations.items()
               if saved["response"].verdict != "NO_LABEL"}
    gates = [category_gate(category, scoped, request.app.state.finals, sources,
                           forced_closed=(tenant, space_id, category) in request.app.state.regime_closed or
                           not request.app.state.qualification_engine.gate_allowed(tenant, space_id),
                           empty_basis="attested" if config.evidence_policy == "attested_only" else "reported")
             for category in config.categories]
    verified = sum(gate.verified for gate in gates)
    confirmed = sum(round((gate.q or 0.0) * gate.verified) for gate in gates)
    accuracy = confirmed / verified if verified else 0.0
    return verified, accuracy, {gate.category: gate.status for gate in gates}


async def _db_transfer_metrics(session: Any, request: Request, tenant: str, space_id: UUID,
                               config: SpaceCreate, evidence_policy: str) -> tuple[int, float, dict[str, str]]:
    gates = []
    for category in config.categories:
        window, finals, sources = await flows._gate_window(session, tenant, space_id, category)
        forced = await flows._durable_gate_closure(session, request, tenant, space_id, category)
        gates.append(category_gate(category, window, finals, sources, forced_closed=forced,
                                   empty_basis="attested" if evidence_policy == "attested_only" else "reported"))
    verified = sum(gate.verified for gate in gates)
    confirmed = sum(round((gate.q or 0.0) * gate.verified) for gate in gates)
    accuracy = confirmed / verified if verified else 0.0
    return verified, accuracy, {gate.category: gate.status for gate in gates}


def _memory_package(request: Request, tenant: str, donor_id: UUID, recipient_id: UUID,
                    mapping: Mapping[str, dict[str, str]] | None) -> TransferPackage:
    donor = _memory_space(request, tenant, donor_id)
    recipient = _memory_space(request, tenant, recipient_id)
    validation = TransferPolicy.validate_compatibility(donor.config, recipient.config, mapping)
    if not validation.compatible:
        raise HTTPException(422, validation.as_dict())
    donor_scorer = request.app.state.scorers.get((tenant, donor_id)) or build_scorer(donor.config)
    verified, accuracy, gate_status = _memory_transfer_metrics(request, tenant, donor_id, donor.config)
    return TransferPolicy.prepare_transfer(donor_id, recipient_id, {
        "donor_space": donor.config, "recipient_space": recipient.config,
        "tensor": tensor(donor_scorer), "mapping": mapping,
        "donor_verified_count": verified, "donor_accuracy": accuracy,
        "donor_gate_status": gate_status,
    })


def _log_entry(tenant: str, transfer_id: UUID, package: TransferPackage) -> dict[str, Any]:
    return dict(id=str(transfer_id), tenant_id=tenant, source_space_id=str(package.donor_space_id),
                target_space_id=str(package.recipient_space_id), transferred_at=package.transfer_timestamp,
                centroid_count=package.shape[0] * package.shape[1], category_count=package.shape[0],
                factor_coverage=factor_coverage(package.categories, package.actions, package.factors, package.shape[1] // len(package.actions)))


def _transfer_response(package: TransferPackage, validation: Any) -> dict[str, Any]:
    return {**validation.as_dict(), "donor_space_id": str(package.donor_space_id),
            "recipient_space_id": str(package.recipient_space_id),
            "donor_verified_count": package.donor_verified_count,
            "donor_accuracy": package.donor_accuracy,
            "donor_gate_status": package.donor_gate_status}


@router.post("/spaces/{space_id}/transfer/validate")
async def validate_transfer(space_id: UUID, payload: TransferValidateIn, request: Request,
                            tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    feature_gate.require(access_plan(request), "transfer")
    require_role(request, {"owner"})
    if request.app.state.store is None:
        recipient = _memory_space(request, tenant, space_id)
        donor = _memory_space(request, tenant, payload.donor_space_id)
        validation = TransferPolicy.validate_compatibility(donor.config, recipient.config, payload.mapping)
        return {**validation.as_dict(), "donor_space_id": str(payload.donor_space_id),
                "recipient_space_id": str(space_id)}
    async with request.app.state.store.sessions() as session:
        rows = list((await session.execute(select(space_table).where(
            space_table.c.tenant_id == tenant, space_table.c.deleted_at.is_(None),
            space_table.c.id.in_((str(space_id), str(payload.donor_space_id)))))).mappings())
    by_id = {str(row["id"]): row for row in rows}
    donor_row, recipient_row = by_id.get(str(payload.donor_space_id)), by_id.get(str(space_id))
    if donor_row is None or recipient_row is None:
        raise HTTPException(404, "Space not found")
    validation = TransferPolicy.validate_compatibility(
        SpaceCreate.model_validate(donor_row["config"]), SpaceCreate.model_validate(recipient_row["config"]), payload.mapping)
    return {**validation.as_dict(), "donor_space_id": str(payload.donor_space_id),
            "recipient_space_id": str(space_id)}


@router.post("/spaces/{space_id}/transfer/apply")
async def apply_transfer(space_id: UUID, payload: TransferApplyIn, request: Request,
                         tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    feature_gate.require(access_plan(request), "transfer")
    require_role(request, {"owner"})
    if request.app.state.store is None:
        with request.app.state.write_lock:
            recipient = _memory_space(request, tenant, space_id)
            donor = _memory_space(request, tenant, payload.donor_space_id)
            recipient_decisions = [item for item in request.app.state.decisions.values()
                         if item.tenant == tenant and item.space_id == space_id]
            if recipient_decisions and not payload.confirm_overwrite:
                raise HTTPException(409, "Recipient space is not empty; confirm_overwrite is required")
            package = _memory_package(request, tenant, payload.donor_space_id, space_id, payload.mapping)
            existing_scorer = request.app.state.scorers.get((tenant, space_id))
            pre_state = snapshot_scorer(existing_scorer, recipient.revision) if existing_scorer is not None else None
            scorer = existing_scorer or build_scorer(recipient.config)
            result = TransferPolicy.apply_transfer(space_id, package, scorer,
                                                   confirm_overwrite=payload.confirm_overwrite,
                                                   recipient_empty=not recipient_decisions)
            request.app.state.scorers[(tenant, space_id)] = scorer
            recipient.revision += 1
            transfer_id = uuid4()
            history = getattr(request.app.state, "transfer_history", {})
            request.app.state.transfer_history = history
            history.setdefault((tenant, space_id), []).append({
                "id": str(transfer_id), "tenant_id": tenant, "recipient_space_id": str(space_id),
                "donor_space_id": str(payload.donor_space_id), "created_at": package.transfer_timestamp.isoformat(),
                "decisions_at_transfer": len(recipient_decisions), "donor_verified_count": package.donor_verified_count,
                "donor_accuracy": package.donor_accuracy, "donor_gate_status": package.donor_gate_status,
                "mapping": package.mapping,
                "package": package.as_dict(), "pre_state": pre_state, "reverted_at": None,
            })
            from jm_hosted.scoring.graduation import GraduationLedger
            ledger = request.app.state.graduation_ledgers.setdefault((tenant, space_id), GraduationLedger())
            for category in recipient.config.categories:
                ledger.record_transition(tenant, space_id, category, ledger.current_level(category), "SHADOW",
                                         {"transfer": result.donor_provenance}, trigger="transfer_applied")
            request.app.state.transfer_log.append(_log_entry(tenant, transfer_id, package))
            return {**result.as_dict(), "transfer_id": str(transfer_id), "transfer_log_id": str(transfer_id)}
    async with request.app.state.store.space_write(tenant, exclusive=True) as session:
        rows = list((await session.execute(select(space_table).where(
            space_table.c.tenant_id == tenant, space_table.c.deleted_at.is_(None),
            space_table.c.id.in_((str(space_id), str(payload.donor_space_id)))
        ).order_by(space_table.c.id).with_for_update())).mappings())
        by_id = {str(row["id"]): row for row in rows}
        donor_row, recipient_row = by_id.get(str(payload.donor_space_id)), by_id.get(str(space_id))
        if donor_row is None or recipient_row is None:
            raise HTTPException(404, "Space not found")
        donor_config = SpaceCreate.model_validate(donor_row["config"])
        recipient_config = SpaceCreate.model_validate(recipient_row["config"])
        validation = TransferPolicy.validate_compatibility(donor_config, recipient_config, payload.mapping)
        if not validation.compatible:
            raise HTTPException(422, validation.as_dict())
        decisions_count = await session.scalar(select(func.count()).select_from(decisions).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id)))
        if int(decisions_count or 0) and not payload.confirm_overwrite:
            raise HTTPException(409, "Recipient space is not empty; confirm_overwrite is required")
        secret = flows._checkpoint_secret(request.app.state.settings, donor_row)
        donor_scorer = flows._scorer(donor_row, tenant, secret)
        verified, accuracy, gate_status = await _db_transfer_metrics(
            session, request, tenant, UUID(str(payload.donor_space_id)), donor_config, donor_row["evidence_policy"])
        package = TransferPolicy.prepare_transfer(payload.donor_space_id, space_id, {
            "donor_space": donor_config, "recipient_space": recipient_config, "tensor": tensor(donor_scorer),
            "mapping": payload.mapping, "donor_verified_count": verified, "donor_accuracy": accuracy,
            "donor_gate_status": gate_status,
        })
        pre_state = {"revision": int(recipient_row["revision"]), "tensor": list(recipient_row["tensor"]),
                     "scorer_runtime": recipient_row["scorer_runtime"], "checkpoint_mac": recipient_row["checkpoint_mac"]}
        recipient_secret = flows._checkpoint_secret(request.app.state.settings, recipient_row)
        recipient_scorer = flows._scorer(recipient_row, tenant, recipient_secret)
        result = TransferPolicy.apply_transfer(space_id, package, recipient_scorer,
                                               confirm_overwrite=payload.confirm_overwrite,
                                               recipient_empty=not bool(decisions_count))
        new_revision = int(recipient_row["revision"]) + 1
        state = capture(recipient_scorer, new_revision)
        state["key_version"] = request.app.state.settings.zdr_key_version
        await session.execute(update(space_table).where(
            space_table.c.tenant_id == tenant, space_table.c.id == str(space_id)).values(
                revision=new_revision, tensor=tensor(recipient_scorer).flatten(order="C").tolist(),
                scorer_runtime=state, checkpoint_mac=mac(state, tenant, str(space_id),
                                                          flows._secret(request.app.state.settings, state["key_version"]))))
        transfer_id = uuid4()
        await session.execute(insert(transfer_history).values(
            id=str(transfer_id), tenant_id=tenant, recipient_space_id=str(space_id),
            donor_space_id=str(payload.donor_space_id), created_at=package.transfer_timestamp,
            decisions_at_transfer=int(decisions_count or 0), donor_verified_count=package.donor_verified_count,
            donor_accuracy=package.donor_accuracy, donor_gate_status=package.donor_gate_status,
            mapping=package.mapping, package=package.as_dict(), pre_state=pre_state))
        evidence = {"transfer": {"donor_space_id": str(payload.donor_space_id),
                                  "donor_accuracy": package.donor_accuracy,
                                  "donor_verified_count": package.donor_verified_count,
                                  "mapping": package.mapping}}
        for category in recipient_config.categories:
            previous = await session.scalar(select(graduation_ledger.c.new_level).where(
                graduation_ledger.c.tenant_id == tenant, graduation_ledger.c.space_id == str(space_id),
                graduation_ledger.c.category_id == category).order_by(
                    graduation_ledger.c.timestamp.desc(), graduation_ledger.c.id.desc()).limit(1))
            await session.execute(insert(graduation_ledger).values(
                id=str(uuid4()), tenant_id=tenant, space_id=str(space_id), category_id=category,
                previous_level=previous or "SHADOW", new_level="SHADOW", timestamp=package.transfer_timestamp,
                evidence_json=evidence, trigger="transfer_applied", receipt_id=None))
        await session.execute(insert(transfer_log).values(**_log_entry(tenant, transfer_id, package)))
        return {**result.as_dict(), "transfer_id": str(transfer_id), "transfer_log_id": str(transfer_id)}


@router.post("/spaces/{space_id}/transfer/revert")
async def revert_transfer(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> dict[str, Any]:
    feature_gate.require(access_plan(request), "transfer")
    require_role(request, {"owner"})
    if request.app.state.store is None:
        with request.app.state.write_lock:
            _memory_space(request, tenant, space_id)
            histories = getattr(request.app.state, "transfer_history", {}).get((tenant, space_id), [])
            active = next((item for item in reversed(histories) if item.get("reverted_at") is None), None)
            if active is None:
                raise HTTPException(404, "No active transfer found")
            reset = request.app.state.scorer_resets.get((tenant, space_id))
            if reset is not None and datetime.fromisoformat(active["created_at"]) <= reset:
                raise HTTPException(409, "Transfer predates the current scorer")
            recipient_decisions = [item for item in request.app.state.decisions.values()
                         if item.tenant == tenant and item.space_id == space_id]
            since = max(0, len(recipient_decisions) - int(active["decisions_at_transfer"]))
            if since > 50:
                raise HTTPException(409, "Transfer revert window expired")
            recipient = _memory_space(request, tenant, space_id)
            current_revision = recipient.revision
            pre_state = active["pre_state"]
            if pre_state is None:
                request.app.state.scorers.pop((tenant, space_id), None)
            else:
                scorer = request.app.state.scorers.setdefault((tenant, space_id), build_scorer(recipient.config))
                restore_scorer(scorer, pre_state)
            recipient.revision = current_revision + 1
            active["reverted_at"] = datetime.now(timezone.utc).isoformat()  # TIMING-SAFE: server-owned UTC timestamp
            from jm_hosted.scoring.graduation import GraduationLedger
            ledger = request.app.state.graduation_ledgers.setdefault((tenant, space_id), GraduationLedger())
            for category in recipient.config.categories:
                ledger.observe(tenant, space_id, category, category_gate(category, [], {}), 0)
            return {"reverted": True, "decisions_since_transfer": since}
    async with request.app.state.store.space_write(tenant, exclusive=True) as session:
        recipient_row = (await session.execute(select(space_table).where(
            space_table.c.tenant_id == tenant, space_table.c.id == str(space_id),
            space_table.c.deleted_at.is_(None)).with_for_update())).mappings().first()
        if recipient_row is None:
            raise HTTPException(404, "Space not found")
        history = (await session.execute(select(transfer_history).where(
            transfer_history.c.tenant_id == tenant, transfer_history.c.recipient_space_id == str(space_id),
            transfer_history.c.reverted_at.is_(None)).order_by(
                transfer_history.c.created_at.desc(), transfer_history.c.id.desc()).limit(1))).mappings().first()
        if history is None:
            raise HTTPException(404, "No active transfer found")
        if recipient_row["scorer_reset_at"] is not None and history["created_at"] <= recipient_row["scorer_reset_at"]:
            raise HTTPException(409, "Transfer predates the current scorer")
        current_count = await session.scalar(select(func.count()).select_from(decisions).where(
            decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id)))
        since = max(0, int(current_count or 0) - int(history["decisions_at_transfer"]))
        if since > 50:
            raise HTTPException(409, "Transfer revert window expired")
        pre_state = history["pre_state"]
        checkpoint = {**recipient_row, **{key: pre_state[key] for key in (
            "revision", "tensor", "scorer_runtime", "checkpoint_mac")}}
        secret = flows._checkpoint_secret(request.app.state.settings, checkpoint)
        scorer = flows._scorer(checkpoint, tenant, secret)
        new_revision = int(recipient_row["revision"]) + 1
        state = capture(scorer, new_revision)
        state["key_version"] = request.app.state.settings.zdr_key_version
        await session.execute(update(space_table).where(
            space_table.c.tenant_id == tenant, space_table.c.id == str(space_id)).values(
                revision=new_revision, tensor=pre_state["tensor"], scorer_runtime=state,
                checkpoint_mac=mac(state, tenant, str(space_id),
                                  flows._secret(request.app.state.settings, state["key_version"]))))
        await session.execute(update(transfer_history).where(
            transfer_history.c.id == history["id"], transfer_history.c.tenant_id == tenant).values(
                reverted_at=datetime.now(timezone.utc)))  # TIMING-SAFE: server-owned UTC timestamp
        from jm_hosted.scoring.graduation import append_db_transition
        for category in SpaceCreate.model_validate(recipient_row["config"]).categories:
            await append_db_transition(session, tenant, space_id, category, category_gate(category, [], {}),
                                       0, False, None, "evidence_insufficient", False)
        return {"reverted": True, "decisions_since_transfer": since}

@router.delete("/spaces/{space_id}", status_code=204)
async def delete_space(space_id: UUID, request: Request, tenant: str = Depends(tenant_id)) -> None:
    require_role(request, {"owner"})
    if request.app.state.store is None:
        with request.app.state.write_lock:
            deleted = request.app.state.spaces.pop((tenant, space_id), None) is not None
            for gold in request.app.state.gold_decisions.pop((tenant, space_id), {}).values():
                request.app.state.finals.pop(gold.receipt_id, None)
            request.app.state.expertise_policies.pop((tenant, space_id), None)
            for key, row in list(request.app.state.expertise_records.items()):
                if row["tenant_id"] == tenant and row["space_id"] == str(space_id):
                    if key[0] == "expertise_capacity" and row["bucket"] == "external-total":
                        continue
                    del request.app.state.expertise_records[key]
            if deleted:
                for key, agent in request.app.state.eval_agents.items():
                    if key[0] == tenant and agent.space_id == space_id and agent.is_active:
                        request.app.state.eval_agents[key] = agent.model_copy(update={
                            "is_active": False, "updated_at": server_now()})
                for key, chain in list(request.app.state.decision_chains.items()):
                    if chain["tenant_id"] == tenant and str(space_id) in (chain["source_space_id"], chain["target_space_id"]):
                        del request.app.state.decision_chains[key]
    else:
        deleted = await request.app.state.store.delete_space(tenant, str(space_id))
    if not deleted:
        raise HTTPException(404, "Space not found")


@router.get("/spaces", response_model=SpacePage)
async def list_spaces(request: Request, tenant: str = Depends(tenant_id), limit: int = 50, cursor: UUID | None = None, as_of: date | None = None) -> SpacePage:
    if as_of is not None:
        feature_gate.require(access_plan(request), "policy_routing")
    if limit < 1 or limit > 100:
        raise HTTPException(422, "Invalid page limit")
    if request.app.state.store is not None:
        return await flows.list_spaces(request.app.state.store, tenant, limit, cursor, as_of)
    with request.app.state.write_lock:
        rows = sorted((s for (owner, _), s in request.app.state.spaces.items() if owner == tenant
                       and (cursor is None or s.id > cursor) and (as_of is None or policy.contains(s.config, as_of))),
                      key=lambda s: s.id)
    return SpacePage(items=rows[:limit], next_cursor=str(rows[limit - 1].id) if len(rows) > limit else None)

@router.patch("/spaces/{space_id}", response_model=Space)
async def update_dates(space_id: UUID, payload: PolicyDates, request: Request, tenant: str = Depends(tenant_id)) -> Space:
    feature_gate.require(access_plan(request), "policy_routing")
    require_role(request, {"owner"})
    if request.app.state.store is not None:
        return await policy.change_dates(request.app.state.store, tenant, space_id, payload)
    with request.app.state.write_lock:
        space = _memory_space(request, tenant, space_id)
        config = policy.merged(space.config, payload)
        others = (s for (owner, _), s in request.app.state.spaces.items() if owner == tenant)
        policy.check_memory(space_id, config, others)
        space.config = config
        return space


def memory_policy(request: Request, tenant: str, day: date) -> Space:
    return policy.choose(s for (owner, _), s in request.app.state.spaces.items()
                         if owner == tenant and policy.contains(s.config, day))


async def resolve_policy(request: Request, tenant: str, day: date) -> Space:
    store = request.app.state.store
    if store is not None:
        async with store.sessions() as session:
            return await policy.resolve_db(session, tenant, day)
    with request.app.state.write_lock:
        return memory_policy(request, tenant, day)


@router.get("/spaces/route", response_model=RoutedSpace)
async def route_space(as_of: date, request: Request, tenant: str = Depends(tenant_id)) -> RoutedSpace:
    feature_gate.require(access_plan(request), "policy_routing")
    if request.app.state.store is not None:
        return await flows.routed_space(request.app.state.store, tenant, as_of, request)
    with request.app.state.write_lock:
        space = memory_policy(request, tenant, as_of)
        gate = await get_gate(space.id, request, tenant)
        return RoutedSpace(**space.model_dump(), gate=gate)
