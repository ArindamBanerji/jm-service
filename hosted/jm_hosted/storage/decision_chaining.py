"""Verified, reference-scoped factor handoffs through the entity/config store.

A reference identifies one business case across spaces. Each target has a separate
companion entity for that reference. It is never selected by space alone. Ordinary
entity links remain intra-space, and score/verify retain their own receipt and gate.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any
from uuid import UUID, uuid4, uuid5

from sqlalchemy import insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted._typing import Request
from jm_hosted.db.models import (chain_propagation_log, decision_chains, entities, entity_config,
                                 entity_timeline, spaces)
from jm_hosted.entities.entity_models import merge_patch
from jm_hosted.storage.entity_binding import save_binding
from jm_hosted.models import SpaceCreate, Verification, VerifyIn
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.scoring.oracle import Decision

logger = logging.getLogger(__name__)


def snapshot_id(space: UUID, reference: str) -> UUID:
    return uuid5(space, "jm-decision-chain:" + reference)


def extract(state: Any, mapping: Any, tenant: str, config: SpaceCreate) -> dict[str, float]:
    data = open_sealed(state, tenant, "entity.state") if state.get("alg") else state
    return {target: data[field] for field, target in mapping.items() if target in config.factors and field in data}


def memory_inputs(request: Request, tenant: str, space: UUID, reference: str, config: SpaceCreate) -> dict[str, float]:
    entity_id = snapshot_id(space, reference)
    row = request.app.state.entities.get((tenant, entity_id))
    link = request.app.state.entity_configs.get((entity_id, space))
    if row is None or link is None:
        return {}
    return extract(row["state"], link["factor_map"], tenant, config)


async def db_inputs(session: AsyncSession, tenant: str, space: UUID, reference: str,
                    config: SpaceCreate) -> dict[str, float]:
    row = (await session.execute(select(entities.c.state, entity_config.c.factor_map)
        .join(entity_config, entity_config.c.entity_id == entities.c.id)
        .where(entities.c.id == str(snapshot_id(space, reference)), entities.c.tenant_id == tenant,
               entities.c.space_id == str(space), entity_config.c.space_id == str(space)))).first()
    return extract(row.state, row.factor_map, tenant, config) if row else {}


def mapped_values(mapping: dict[str, str], config: SpaceCreate, decision: Decision,
                  response: Verification, payload: VerifyIn) -> dict[str, float]:
    issued = dict(zip(config.factors, decision.factors, strict=True))
    fields = {**issued, **{"factor:" + k: v for k, v in issued.items()}, "confirmed": float(response.verdict == "CONFIRM")}
    # Actions are categorical. Expose the verified choice as unit-valued indicators.
    fields.update({"action:" + action: float(response.resolved_action == action) for action in config.actions})
    fields.pop("outcome_quality", None)
    if payload.outcome_quality is not None:
        fields["outcome_quality"] = payload.outcome_quality
    if not mapping.keys() <= fields.keys():
        raise ValueError("Mapped outcome field unavailable")
    return {target: fields[source] for source, target in mapping.items()}


async def write_snapshot(request: Request, session: AsyncSession | None, tenant: str, target: UUID,
                         reference: str, receipt: UUID, values: dict[str, float]) -> None:
    entity_id = snapshot_id(target, reference)
    now = datetime.now(timezone.utc)
    if session is None:
        if ((tenant, entity_id) in getattr(request.app.state, "retired_entity_keys", set()) or
                (tenant, target) in getattr(request.app.state, "entity_erasure_barriers", {})):
            raise ValueError("Target entity unavailable")
        row = request.app.state.entities.get((tenant, entity_id))
    else:
        if await session.scalar(text("SELECT 1 FROM entity_erasure_barriers WHERE space_id=:space"), {"space": str(target)}):
            raise ValueError("Target entity unavailable")
        row = (await session.execute(select(entities).where(entities.c.id == str(entity_id),
            entities.c.tenant_id == tenant, entities.c.space_id == str(target)).with_for_update())).mappings().first()
        journal = request.app.state.store.journal
        if row is None and journal is not None and await journal.entity_status_any(tenant, str(entity_id)):
            raise ValueError("Target entity unavailable")
    prior = row["state"] if row else {}
    prior = open_sealed(prior, tenant, "entity.state") if prior.get("alg") else prior
    # Entity field keys are more restricted than space factor names. Use stable
    # machine keys and retain the original user-facing names in the entity link.
    binding = {"f_" + uuid5(target, k).hex: k for k in values}
    patch = {field: values[name] for field, name in binding.items()}
    state = seal(merge_patch(prior, patch), tenant, "entity.state")
    changes = dict(state=state, revision=(int(row["revision"]) if row else 0) + 1, updated_at=now)
    new = dict(id=str(entity_id), space_id=str(target), tenant_id=tenant, entity_type="system",
               display_name="Decision chain snapshot", metadata={}, created_at=now, last_seq=0, **changes)
    event = dict(id=str(uuid4()), entity_id=str(entity_id), receipt_id=str(receipt), created_at=now,
                 event_type="updated", source="api", event_data={"fields": list(values), "operation": "chain"})
    if session is None:
        await save_binding(request, None, entity_id, target, binding, 1, now, merge=True)
        request.app.state.entities[tenant, entity_id] = {**(row or new), **changes}
        request.app.state.entity_timeline.setdefault((tenant, entity_id), []).append(event)
    else:
        if row:
            await session.execute(update(entities).where(entities.c.id == str(entity_id)).values(**changes))
        else:
            await session.execute(insert(entities).values(**new))
        await save_binding(request, session, entity_id, target, binding, 1, now, merge=True)
        await session.execute(insert(entity_timeline).values(**event))


async def propagate(request: Request, session: AsyncSession | None, tenant: str, config: SpaceCreate,
                    decision: Decision, payload: VerifyIn, response: Verification) -> None:
    from jm_hosted.billing.feature_gate import access_plan, gate
    if not gate.check(access_plan(request), "chaining"):
        return
    if not response.learned or decision.tenant_zdr or getattr(request.state, "zdr", False):
        return
    src = str(decision.space_id)
    try:
        if session is None:
            targets = [(c, request.app.state.spaces[tenant, UUID(c["target_space_id"])].config)
                       for c in request.app.state.decision_chains.values()
                       if c["tenant_id"] == tenant and c["source_space_id"] == src]
        else:
            async with session.begin_nested():
                rows = (await session.execute(select(decision_chains, spaces.c.config)
                    .join(spaces, spaces.c.id == decision_chains.c.target_space_id)
                    .where(decision_chains.c.source_space_id == src, decision_chains.c.tenant_id == tenant,
                           spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None))
                    .order_by(decision_chains.c.target_space_id))).mappings()
                targets = [(r, SpaceCreate.model_validate(r["config"])) for r in rows]
    except Exception:
        logger.warning("Decision chain lookup failed for receipt %s", decision.receipt_id, exc_info=True)
        response.propagation_errors.append("Chain lookup failed")
        return
    for chain, target in targets:
        event = dict(id=str(uuid4()), tenant_id=tenant, original_chain_id=chain["id"], chain_id=chain["id"],
                     source_space_id=src, target_space_id=chain["target_space_id"], source_receipt_id=str(decision.receipt_id),
                     factors_written={}, status="failed", error_detail=None, propagated_at=datetime.now(timezone.utc))
        try:
            values = mapped_values(chain["factor_mapping"], config, decision, response, payload)
            if values.keys() - set(target.factors):
                raise ValueError("Target factor no longer exists")
            dst = UUID(chain["target_space_id"])
            if session is None:
                await write_snapshot(request, None, tenant, dst, decision.reference_id, decision.receipt_id, values)
            else:
                async with session.begin_nested():
                    await write_snapshot(request, session, tenant, dst, decision.reference_id, decision.receipt_id, values)
                    await session.execute(insert(chain_propagation_log).values(**{**event, "factors_written": values, "status": "success"}))
            event.update(factors_written=values, status="success")
            response.propagated_to.append(target.name)
        except Exception as exc:
            logger.warning("Decision chain %s failed for receipt %s", chain["id"], decision.receipt_id, exc_info=True)
            reason = ("Mapped outcome field unavailable" if isinstance(exc, ValueError) and
                      str(exc) == "Mapped outcome field unavailable" else "Target snapshot write failed")
            event["error_detail"] = reason
            response.propagation_errors.append(f"{target.name}: {reason}")
            if session is not None:
                try:
                    async with session.begin_nested():
                        await session.execute(insert(chain_propagation_log).values(**event))
                except Exception:
                    logger.warning("Could not record failed propagation for chain %s", chain["id"], exc_info=True)
        if session is None:
            request.app.state.chain_events[chain["id"], decision.receipt_id] = event
