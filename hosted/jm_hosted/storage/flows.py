"""Database-backed score, verify and gate transactions."""
from __future__ import annotations

import hashlib
import json
import os
import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

import numpy as np
from fastapi import HTTPException, Request
from sqlalchemy import func, insert, null, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from jm_hosted.db.models import (billing_accounts, decisions, deliveries, meter_outbox, monthly_usage,
                                 observations, spaces, tenants, webhook_configs)
from jm_hosted.billing.tiers import tier as entitlement
from jm_hosted.models import GateView, Reference, Score, ScoreIn, Space, SpaceCreate, SpacePage, Verification, VerifyIn
from jm_hosted.safety.audit import append as audit_append
from jm_hosted.safety.zdr import compute_commitment, verify_commitment
from jm_hosted.scoring.checkpoint import capture, mac, restore
from jm_hosted.scoring.evidence import resolve_evidence
from jm_hosted.scoring.gate import autonomy, category_gate
from jm_hosted.scoring.oracle import Decision as OracleDecision, adjudicate
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_factors, vector
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.storage.schema import version_table

ENGINE_VERSION = "gae-0.8.0"
_billing_log = logging.getLogger("jm_hosted.billing")


async def _enforce_spend_cap(session: AsyncSession, tenant: str, month: date, rate: Decimal,
                             *, alert: bool = True) -> None:
    table = version_table(session.bind.dialect.name) if session.bind is not None else "alembic_version"
    revision = (await session.execute(text(f"SELECT version_num FROM {table}"))).scalar_one()
    # The populated-006 migration rehearsal runs the old schema until its upgrade.
    if revision in {"006_checkout_intents", "007_ledger_snapshot"}:
        return
    cap_row = (await session.execute(select(billing_accounts.c.spend_cap_usd,
        billing_accounts.c.spend_cap_alert_pct).where(billing_accounts.c.tenant_id == tenant))).one()
    if cap_row.spend_cap_usd is None:
        return
    spent = (await session.execute(select(func.sum(meter_outbox.c.quantity * meter_outbox.c.unit_usd))
        .where(meter_outbox.c.tenant_id == tenant, meter_outbox.c.month == month))).scalar_one()
    projected = Decimal(str(spent or 0)) + rate
    cap = Decimal(str(cap_row.spend_cap_usd))
    if projected > cap:
        raise HTTPException(402, "Monthly spend cap exceeded")
    if alert and projected >= cap * Decimal(str(cap_row.spend_cap_alert_pct)):
        _billing_log.warning("Tenant %s reached spend cap alert threshold", tenant)


def _secret() -> bytes:
    secret = os.environ.get("ZDR_MASTER_KEY", "").encode()
    if len(secret) < 32:
        raise HTTPException(503, "Checkpoint key unavailable")
    return secret


def _scorer(row: Any, tenant: str) -> Any:
    config = SpaceCreate.model_validate(row["config"])
    scorer = build_scorer(config)
    expected_shape = list(scorer.mu.shape)
    if row["engine_version"] != ENGINE_VERSION or row["shape"] != expected_shape:
        raise HTTPException(503, "Scorer checkpoint shape or version invalid")
    state = row["scorer_runtime"]
    if state is None or row["checkpoint_mac"] is None:
        raise HTTPException(503, "Scorer checkpoint unavailable")
    try:
        restore(scorer, state, row["checkpoint_mac"], tenant, row["id"], row["revision"], _secret())
        stored = np.asarray(row["tensor"], dtype=np.float64)
        if stored.size != scorer.mu.size or not np.isfinite(stored).all() or not np.array_equal(stored, scorer.mu.flatten(order="C")):
            raise ValueError("Tensor and checkpoint disagree")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(503, "Scorer checkpoint invalid") from None
    return scorer


def _decision(row: Any) -> OracleDecision:
    return OracleDecision(tenant=row["tenant_id"], space_id=UUID(row["space_id"]),
                          receipt_id=UUID(row["receipt_id"]), reference_id=row["reference_id"],
                          scored_at=row["scored_at"].replace(tzinfo=timezone.utc) if row["scored_at"].tzinfo is None else row["scored_at"],
                          category=row["category"], factors=tuple(row["factors"] or ()),
                          recommended_action=row["action"], cold_action=row["cold_action"],
                          confidence=row["score_response"]["confidence"])


async def create_space(store: PostgresStore, tenant: str, payload: SpaceCreate, request: Request) -> Space:  # type: ignore[type-arg]
    scorer = build_scorer(payload)
    space_id = str(uuid4())
    initial = capture(scorer, 0)
    async with store.sessions.begin() as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())
        old = (await session.execute(select(spaces).where(spaces.c.tenant_id == tenant,
                                                         spaces.c.name == payload.name))).mappings().first()
        if old is not None:
            if old["config"] != payload.model_dump(mode="json"):
                raise HTTPException(409, "Conflicting space configuration")
            request.state.replay = True
            return Space(id=UUID(old["id"]), config=payload, revision=old["revision"])
        await session.execute(insert(spaces).values(id=space_id, tenant_id=tenant, name=payload.name,
            config=payload.model_dump(mode="json"), shape=list(scorer.mu.shape),
            tensor_cold=scorer.mu.flatten(order="C").tolist(), tensor=scorer.mu.flatten(order="C").tolist(),
            revision=0, engine_version=ENGINE_VERSION, scorer_runtime=initial,
            checkpoint_mac=mac(initial, tenant, space_id, _secret())))
    return Space(id=UUID(space_id), config=payload, revision=0)


async def list_spaces(store: PostgresStore, tenant: str, limit: int) -> SpacePage:
    rows = await store.list_spaces(tenant)
    return SpacePage(items=[Space(id=UUID(row["id"]), config=SpaceCreate.model_validate(row["config"]),
                                  revision=row["revision"]) for row in rows[:limit]], next_cursor=None)


async def gate(store: PostgresStore, tenant: str, space_id: UUID) -> GateView:
    async with store.sessions() as session:
        space = (await session.execute(select(spaces).where(spaces.c.tenant_id == tenant,
                                                           spaces.c.id == str(space_id)))).mappings().first()
        if space is None:
            raise HTTPException(404, "Space not found")
        rows = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                                                           decisions.c.space_id == str(space_id)))).mappings().all()
        final_rows = (await session.execute(select(observations.c.receipt_id, observations.c.verdict)
            .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
            .where(decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                   observations.c.verdict != "NO_LABEL"))).all()
    finals = {UUID(row.receipt_id): row.verdict for row in final_rows}
    recorded = [_decision(row) for row in rows]
    config = SpaceCreate.model_validate(space["config"])
    return GateView(revision=space["revision"],
                    categories=[category_gate(name, recorded, finals) for name in config.categories])


async def score(store: PostgresStore, tenant: str, space_id: UUID, payload: ScoreIn,
                request_key: UUID, request: Request) -> Score:  # type: ignore[type-arg]
    async with store.sessions.begin() as session:
        tenant_row = (await session.execute(select(tenants.c.id, tenants.c.zdr)
            .where(tenants.c.id == tenant))).mappings().first()
        if tenant_row is None:
            raise HTTPException(404, "Tenant not found")
        row = (await session.execute(select(spaces).where(spaces.c.tenant_id == tenant,
                                                        spaces.c.id == str(space_id)))).mappings().first()
        if row is None:
            raise HTTPException(404, "Space not found")
        now = datetime.now(timezone.utc)
        config = SpaceCreate.model_validate(row["config"])
        if payload.category not in config.categories:
            raise HTTPException(422, "Unknown category")
        try:
            factors = vector(config, payload.factors)
        except ValueError:
            raise HTTPException(422, "Invalid factors") from None
        zdr = bool(tenant_row["zdr"])
        digest = (compute_commitment(tenant, space_id, request_key, payload, 1,
                                     tenant_secret=_secret(), factor_order=config.factors) if zdr else
                  hashlib.sha256(json.dumps(payload.model_dump(mode="json"), sort_keys=True, allow_nan=False).encode()).hexdigest())
        old = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                                                            decisions.c.space_id == str(space_id),
                                                            decisions.c.request_key == str(request_key)))).mappings().first()
        if old is not None:
            if old["request_hash"] != digest:
                raise HTTPException(409, "Conflicting request replay")
            request.state.replay = True
            return Score.model_validate(old["score_response"])
        scorer = _scorer(row, tenant)
        ranked = score_factors(scorer, factors, config.categories.index(payload.category))
        cold = score_factors(build_scorer(config), factors, config.categories.index(payload.category))[0].action
        window = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                         decisions.c.space_id == str(space_id), decisions.c.category == payload.category)
                         .order_by(decisions.c.scored_at.desc(), decisions.c.receipt_id.desc()).limit(100))).mappings().all()
        final_rows = (await session.execute(select(observations.c.receipt_id, observations.c.verdict)
                         .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
                         .where(decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                                observations.c.verdict != "NO_LABEL"))).all()
        finals = {UUID(r.receipt_id): r.verdict for r in final_rows}
        gate = category_gate(payload.category, [_decision(d) for d in window], finals)
        confirmed = sum(finals.get(UUID(d["receipt_id"])) == "CONFIRM" for d in window)
        tier = autonomy(gate, confirmed, bool(row["config"].get("admin_act_enabled", False)))
        receipt = str(uuid4())
        result = Score(receipt_id=UUID(receipt), action=ranked[0].action, ranked=ranked,
                       confidence=ranked[0].probability, category=payload.category, tier=tier,
                       revision=row["revision"])
        # Audit, quota, and month-close share a tenant fence. Hold it only for
        # the commit tail; centroid scoring above uses plain reads.
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())
        now = datetime.now(timezone.utc)
        month = now.date().replace(day=1)
        old = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
            decisions.c.space_id == str(space_id), decisions.c.request_key == str(request_key)))).mappings().first()
        if old is not None:
            if old["request_hash"] != digest:
                raise HTTPException(409, "Conflicting request replay")
            request.state.replay = True
            return Score.model_validate(old["score_response"])
        usage_before = (await session.execute(select(monthly_usage).where(
            monthly_usage.c.tenant_id == tenant, monthly_usage.c.month == month))).mappings().first()
        account = (await session.execute(select(billing_accounts.c.tenant_id,
            billing_accounts.c.account_status, billing_accounts.c.writable_space,
            billing_accounts.c.pending_plan, billing_accounts.c.effective_at)
            .where(billing_accounts.c.tenant_id == tenant))).mappings().first()
        if account is not None and account["account_status"] == "past_due":
            raise HTTPException(402, "Account past due")
        previous_plan = None
        if usage_before is None:
            previous_plan = (await session.execute(select(monthly_usage.c.plan).where(
                monthly_usage.c.tenant_id == tenant, monthly_usage.c.month < month)
                .order_by(monthly_usage.c.month.desc()).limit(1))).scalar_one_or_none()
        plan = usage_before["plan"] if usage_before is not None else (previous_plan or "explorer")
        if account is not None and account["pending_plan"] and account["effective_at"] is not None:
            effective = account["effective_at"]
            if effective.tzinfo is None:
                effective = effective.replace(tzinfo=timezone.utc)
            if effective <= now and account["account_status"] != "pending_checkout":
                plan = account["pending_plan"]
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant)
                                      .values(pending_plan=None, effective_at=None))
                if usage_before is not None:
                    await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tenant,
                        monthly_usage.c.month == month).values(plan=plan, unit_usd=entitlement(plan).price))
        if account is not None and plan == "explorer":
            if account["writable_space"] is None:
                await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant)
                                      .values(writable_space=str(space_id)))
            elif account["writable_space"] != str(space_id):
                raise HTTPException(402, "Explorer has one writable space")
        decision_insert = cast(Any, pg_insert(decisions) if store.engine.dialect.name == "postgresql"
                               else sqlite_insert(decisions))
        inserted = (await session.execute(decision_insert.values(
            receipt_id=receipt, space_id=str(space_id), tenant_id=tenant,
            request_key=str(request_key), request_hash=digest, mac_key_version=1,
            reference_id=payload.reference.reference_id, reference_tags=payload.reference.reference_tags,
            category=payload.category, factors=null() if zdr else factors.tolist(), tenant_zdr=zdr,
            action=result.action, cold_action=cold, score_response=result.model_dump(mode="json"),
            revision=row["revision"], scored_at=now).on_conflict_do_nothing(
                index_elements=["space_id", "request_key"]).returning(decisions.c.receipt_id))).scalar_one_or_none()
        if inserted is None:
            old = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                decisions.c.space_id == str(space_id), decisions.c.request_key == str(request_key)))).mappings().one()
            if old["request_hash"] != digest:
                raise HTTPException(409, "Conflicting request replay")
            request.state.replay = True
            return Score.model_validate(old["score_response"])
        usage_insert = cast(Any, pg_insert(monthly_usage) if store.engine.dialect.name == "postgresql"
                            else sqlite_insert(monthly_usage))
        await session.execute(usage_insert.values(tenant_id=tenant, month=month, plan=plan,
            scored=0, verified=0, unit_usd=entitlement(plan).price).on_conflict_do_nothing(
                index_elements=["tenant_id", "month"]))
        usage = (await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tenant,
            monthly_usage.c.month == month).values(scored=monthly_usage.c.scored + 1)
            .returning(*monthly_usage.c))).mappings().one()
        plan = usage["plan"]
        rate = entitlement(plan).price
        if entitlement(plan).quota is not None and usage["scored"] > entitlement(plan).quota:
            raise HTTPException(402, "Monthly score quota exceeded")
        if account is not None and rate > 0:
            await _enforce_spend_cap(session, tenant, month, rate)
        if rate > 0:
            await session.execute(insert(meter_outbox).values(receipt_id=receipt, tenant_id=tenant,
                month=month, quantity=1, plan=plan, unit_usd=rate, state="pending", due_at=now))
        await audit_append(session, tenant, "SCORE", object_id=receipt)
        return result


async def verify(store: PostgresStore, tenant: str, space_id: UUID, payload: VerifyIn,
                 request: Request) -> Verification:  # type: ignore[type-arg]
    async with store.sessions.begin() as session:
        space = (await session.execute(select(spaces).where(spaces.c.tenant_id == tenant,
                                                          spaces.c.id == str(space_id)).with_for_update(
                                                              key_share=True))).mappings().first()
        if space is None:
            raise HTTPException(404, "Space not found")
        now = datetime.now(timezone.utc)
        config = SpaceCreate.model_validate(space["config"])
        row = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                                                          decisions.c.space_id == str(space_id),
                                                          decisions.c.receipt_id == str(payload.receipt_id)))).mappings().first()
        if row is None:
            raise HTTPException(404, "Receipt not found")
        decision = _decision(row)
        evidence = resolve_evidence(request, decision, config.oracle_policy, payload)
        if evidence.observed_at != payload.observed_at or not decision.scored_at <= payload.observed_at <= now:
            raise HTTPException(422, "Observation time is invalid")
        if payload.executed_action not in config.actions:
            raise HTTPException(422, "Unknown action")
        request_fields = payload.model_dump(mode="json", exclude={"factors", "signed_evidence"})
        if payload.factors is not None:
            try:
                supplied = ScoreIn(reference=Reference(reference_id=row["reference_id"],
                                                       reference_tags=row["reference_tags"]),
                                   category=row["category"], factors=payload.factors)
                request_fields["factors_commitment"] = compute_commitment(
                    tenant, space_id, row["request_key"], supplied, row["mac_key_version"],
                    tenant_secret=_secret(), factor_order=config.factors)
            except ValueError:
                raise HTTPException(409, "Factor commitment mismatch") from None
        evidence_dict = {"request": request_fields,
                         "evidence": {"tenant": evidence.tenant, "receipt_id": str(evidence.receipt_id),
                                      "reference_id": evidence.reference_id, "evidence_id": evidence.evidence_id,
                                      "observed_at": evidence.observed_at.isoformat(), "state": evidence.state,
                                      "successful_action": evidence.successful_action}}
        digest = hashlib.sha256(json.dumps(evidence_dict, sort_keys=True).encode()).hexdigest()
        old = (await session.execute(select(observations).where(observations.c.receipt_id == str(payload.receipt_id),
                                                                observations.c.evidence_id == payload.evidence_id))).mappings().first()
        if old is not None:
            if old["evidence_hash"] != digest:
                raise HTTPException(409, "Conflicting evidence replay")
            return Verification.model_validate(old["response"])
        prior = (await session.execute(select(observations.c.id).where(
            observations.c.receipt_id == str(payload.receipt_id), observations.c.verdict != "NO_LABEL"))).first()
        if prior is not None:
            raise HTTPException(409, "Final judgment already exists")
        try:
            verdict, resolved = adjudicate(decision, evidence, payload.executed_action, now)
        except ValueError:
            raise HTTPException(422, "Evidence is not valid for this receipt") from None
        window_rows = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                          decisions.c.space_id == str(space_id), decisions.c.category == decision.category)
                          .order_by(decisions.c.scored_at.desc(), decisions.c.receipt_id.desc()).limit(100))).mappings().all()
        final_rows = (await session.execute(select(observations.c.receipt_id, observations.c.verdict)
                         .join(decisions, decisions.c.receipt_id == observations.c.receipt_id)
                         .where(decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                                observations.c.verdict != "NO_LABEL"))).all()
        finals = {UUID(r.receipt_id): r.verdict for r in final_rows}
        if verdict != "NO_LABEL":
            finals[payload.receipt_id] = verdict
        current_gate = category_gate(decision.category, [_decision(d) for d in window_rows], finals)
        learned = verdict != "NO_LABEL" and row in window_rows and current_gate.status == "OPEN"
        revision = space["revision"]
        if learned:
            if row["tenant_zdr"]:
                if payload.factors is None:
                    raise HTTPException(400, "Original factors required")
                original = ScoreIn(reference=Reference(reference_id=row["reference_id"],
                                                       reference_tags=row["reference_tags"]),
                                   category=row["category"], factors=payload.factors)
                if not verify_commitment(row["request_hash"], tenant, space_id, row["request_key"], original,
                                         row["mac_key_version"], tenant_secret=_secret(), factor_order=config.factors):
                    raise HTTPException(409, "Factor commitment mismatch")
                factors = vector(config, payload.factors)
            else:
                factors = np.asarray(row["factors"], dtype=np.float64)
            scorer = _scorer(space, tenant)
            scorer.update(factors, category_index=config.categories.index(decision.category),
                          action_index=config.actions.index(decision.recommended_action),
                          correct=verdict == "CONFIRM",
                          gt_action_index=config.actions.index(resolved) if resolved is not None else None,
                          confidence=decision.confidence)
            revision += 1
            state = capture(scorer, revision)
            await session.execute(update(spaces).where(spaces.c.tenant_id == tenant,
                                                       spaces.c.id == str(space_id))
                                  .values(revision=revision, tensor=scorer.mu.flatten(order="C").tolist(),
                                          scorer_runtime=state, checkpoint_mac=mac(state, tenant, str(space_id), _secret())))
        response = Verification(receipt_id=payload.receipt_id, evidence_id=payload.evidence_id,
                                verdict=verdict, resolved_action=resolved, gate=current_gate,
                                learned=learned, revision=revision)
        observation_id = str(uuid4())
        # Appending audit first keeps the observation's ledger trigger from
        # holding the space advisory fence while a verification is paused.
        # All writes still commit or roll back as one transaction.
        await audit_append(session, tenant, "VERIFY", object_id=str(payload.receipt_id))
        if learned:
            await audit_append(session, tenant, "CENTROID_UPDATE", object_id=str(space_id))
        elif verdict != "NO_LABEL":
            await audit_append(session, tenant, "GATE_HOLD", object_id=str(payload.receipt_id))
        await session.execute(insert(observations).values(id=observation_id, receipt_id=str(payload.receipt_id),
            evidence_id=payload.evidence_id, evidence_hash=digest, observed_at=payload.observed_at,
            verified_at=now, oracle_version=config.oracle_policy, verdict=verdict,
            executed_action=payload.executed_action, resolved_action=resolved,
            response=response.model_dump(mode="json")))
        if verdict != "NO_LABEL":
            month = now.date().replace(day=1)
            usage = (await session.execute(select(monthly_usage).where(monthly_usage.c.tenant_id == tenant,
                                                                        monthly_usage.c.month == month).with_for_update())).mappings().first()
            if usage is None:
                await session.execute(insert(monthly_usage).values(tenant_id=tenant, month=month,
                                                                   plan="explorer", scored=0, verified=1, unit_usd=0))
            else:
                await session.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tenant,
                                                                 monthly_usage.c.month == month)
                                      .values(verified=usage["verified"] + 1))
        if verdict != "NO_LABEL":
            hooks = (await session.execute(select(webhook_configs).where(
                webhook_configs.c.space_id == str(space_id), webhook_configs.c.active.is_(True)))).mappings().all()
            for hook in hooks:
                if verdict in set(hook["events"]):
                    await session.execute(insert(deliveries).values(
                        id=str(uuid4()), hook_id=hook["id"], observation_id=observation_id,
                        payload=response.model_dump(mode="json"), attempts=0, due_at=now,
                        lease_until=None, state="pending"))
        return response
