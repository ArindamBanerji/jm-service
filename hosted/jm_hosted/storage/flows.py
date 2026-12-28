"""Database-backed score, verify and gate transactions."""
# Section map (inclusive source lines)
#   61-203  diagnostics, gate closure, regime and qualification state
#   204-315 checkpoint restoration, receipt and entity snapshot helpers
#   316-581 space lifecycle, gate reads and scoring transactions
#   582-807 verification, learning and observation persistence

from __future__ import annotations

import asyncio
import hashlib
import json

from jm_hosted import expertise
from jm_hosted.timing import server_now, precedes_receipt
from jm_hosted.score_trace import enabled as debug_enabled, trace
from time import perf_counter
from datetime import date, datetime, timezone
from jm_hosted import policy
from typing import Any, cast
from uuid import UUID, uuid4

from dataclasses import replace
from jm_hosted.storage import decision_chaining
import numpy as np
from fastapi import HTTPException
from jm_hosted._typing import Request
from dataclasses import asdict
from jm_hosted.entity_step_change import EntityStepChangeDetector
from sqlalchemy import String, column, func, insert, null, select, table, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from jm_hosted.storage import tasks as task_tracking
from contextlib import nullcontext
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from jm_hosted.config import Settings
from jm_hosted.brain import JMBrain
from jm_hosted.conservation import budget, partitions, integration
from jm_hosted.conservation.schema import policy as conservation_policy
from jm_hosted.db.models import (billing_accounts, decisions, deliveries, graduation_ledger,
                                entities, entity_epochs, entity_hooks, entity_maps, entity_timeline, observations, spaces, tenants, webhook_configs)
from jm_hosted.db.models import json_type, timestamp, uuid_type
from jm_hosted.models import ScorerUpdate, ScorerUpdateResult, GateView, RoutedSpace, Reference, Score, ScoreIn, Space, SpaceCreate, SpacePage, Verification, VerifyIn
from jm_hosted.entity_memory import EntityMemoryStore
from jm_hosted.safety.audit import append as audit_append
from jm_hosted.safety.zdr import compute_commitment, verify_commitment
from jm_hosted.scoring.checkpoint import capture, mac, restore
from jm_hosted.scoring.graduation import append_db_transition
from jm_hosted.scoring.transfer import db_evidence_boundary, observe_db_opening
from jm_hosted.scoring.evidence import resolve_evidence
from jm_hosted.scoring.gate import Issuance, autonomy, category_gate
from jm_hosted.scoring.oracle import Decision as OracleDecision, adjudicate, learning_category, learning_factors
from jm_hosted.scoring.scorer_wrapper import build_scorer, learn_category, score_category, score_factors, tensor, vector
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.storage.purge import lock_lifecycle
from jm_hosted.billing.feature_gate import access_plan, gate as feature_gate
from jm_hosted.billing.metering import initialize_month, usage_snapshot
from jm_hosted.storage.entity_cache import EntityCache, EntityCacheKey
from jm_hosted.storage.entity_snapshot import (
    EntitySnapshot, load_db_snapshot, open_snapshot, receipt_factors, seal_receipt_factors, seal_snapshot,
)
from jm_hosted.scoring.epochs import active_epoch as get_active_epoch
from jm_hosted.storage.entity_hooks import create_final_hook
from jm_hosted.regime.integration import record_verification

# Checkpoint ABI used by restore. Persisted rows already use this identifier.
ENGINE_VERSION = "gae-0.8.0"


def _persistent_uuid(value: UUID | str | None) -> UUID | None:
    if value is None: return None
    if isinstance(value, UUID): return value
    try: return UUID(value)
    except (ValueError, AttributeError): return None

def engine_version(scorer_type: str) -> str:
    # Legacy profile checkpoints retain their original format identifier.
    return "gae-glvq-0.11.1" if scorer_type == "glvq" else ENGINE_VERSION


def _score_debug(enabled: bool, started: float, step: str) -> None:
    if enabled:
        trace(f"score step={step} elapsed_ms={(perf_counter() - started) * 1000:.2f}")

_regime_events = table(
    "regime_events", column("id", uuid_type), column("tenant_id", uuid_type), column("space_id", uuid_type),
    column("detected_at", timestamp), column("regime_type", String), column("severity", String),
    column("evidence", json_type), column("resolved_at", timestamp), column("resolution", String),
    column("category", String))
_qualification_records = table(
    "qualification_records", column("id", uuid_type), column("tenant_id", uuid_type),
    column("space_id", uuid_type), column("qualification_type", String), column("started_at", timestamp),
    column("completed_at", timestamp), column("status", String), column("metrics", json_type))


async def _durable_gate_closure(session: AsyncSession, request: Request, tenant: str, space_id: UUID,
                                category: str) -> bool:
    """Read closure state from durable and request-local safeguards."""
    forced_values: set[object] = getattr(request.app.state, "regime_closed", set())
    forced = (tenant, space_id, category) in forced_values
    for name in ("admin_gate_closed", "forced_gate_closed", "admin_force_closed"):
        values: set[object] = getattr(request.app.state, name, set())
        forced = forced or (tenant, space_id, category) in values or (tenant, space_id) in values
    active_regime = await session.scalar(select(_regime_events.c.id).where(
        _regime_events.c.tenant_id == tenant, _regime_events.c.space_id == str(space_id),
        _regime_events.c.category == category, _regime_events.c.resolved_at.is_(None)).limit(1))
    if active_regime is not None:
        forced = True
    latest = (await session.execute(select(_qualification_records).where(
        _qualification_records.c.tenant_id == tenant, _qualification_records.c.space_id == str(space_id),
        _qualification_records.c.status.in_(("failed", "running", "expired", "passed"))).order_by(
            _qualification_records.c.started_at.desc(), _qualification_records.c.id.desc()).limit(1))).mappings().first()
    durable_qualification_known = False
    if latest is not None:
        metrics = latest["metrics"] if isinstance(latest["metrics"], dict) else {}
        category_metrics = metrics.get(category)
        if isinstance(category_metrics, dict):
            durable_qualification_known = True
            forced = forced or latest["status"] != "passed"
    if not durable_qualification_known:
        qualification = getattr(request.app.state, "qualification_engine", None)
        if qualification is not None and not qualification.gate_allowed(tenant, space_id):
            forced = True
    return forced


async def _persist_regime_events(session: AsyncSession, tenant: str, space_id: UUID,
                                 events: list[dict[str, Any]]) -> None:
    """Persist one active event per category/type while retaining resolved history."""
    if not events:
        return
    active_rows = (await session.execute(select(_regime_events.c.category, _regime_events.c.regime_type).where(
        _regime_events.c.tenant_id == tenant, _regime_events.c.space_id == str(space_id),
        _regime_events.c.resolved_at.is_(None)))).all()
    active = {(str(row[0]), str(row[1])) for row in active_rows}
    for event in events:
        key = (str(event.get("category")), str(event["regime_type"]))
        if key in active:
            continue
        await session.execute(insert(_regime_events).values(
            id=str(event["id"]), tenant_id=tenant, space_id=str(space_id),
            detected_at=event["detected_at"], regime_type=event["regime_type"],
            severity=event.get("severity", "medium"), evidence=event.get("evidence", {}),
            category=event.get("category")))
        active.add(key)


async def _reconstruct_regime_events(session: AsyncSession, request: Request, tenant: str,
                                     space_id: UUID, category: str) -> None:
    """Replay durable outcomes so a new worker can detect an unobserved shift."""
    from jm_hosted.regime.detector import RegimeDetector

    template = getattr(request.app.state, "regime_detector", None)
    detector = RegimeDetector(
        accuracy_window=getattr(template, "accuracy_window", 100),
        accuracy_drop=getattr(template, "accuracy_drop", 0.05),
        action_p_value=getattr(template, "action_p_value", 0.01),
        feature_kl_threshold=getattr(template, "feature_kl_threshold", 0.25),
    )
    rows = (await session.execute(select(decisions.c.receipt_id, decisions.c.factors, decisions.c.scored_at,
        observations.c.verdict, observations.c.executed_action).select_from(
            decisions.join(observations, observations.c.receipt_id == decisions.c.receipt_id)).where(
                decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                decisions.c.category == category, observations.c.verdict != "NO_LABEL").order_by(
                    decisions.c.scored_at, decisions.c.receipt_id))).all()
    for receipt, factors, scored_at, verdict, action in rows:
        values = tuple(receipt_factors(factors, tenant, str(receipt)) or ())
        detector.record(tenant, space_id, category, correct=verdict == "CONFIRM",
                        action=str(action), factors=values, at=scored_at)
    await _persist_regime_events(session, tenant, space_id,
                                 detector.events(tenant, space_id, include_resolved=False))


async def _persist_qualification_state(session: AsyncSession, request: Request, tenant: str,
                                       space_id: UUID) -> None:
    qualification = getattr(request.app.state, "qualification_engine", None)
    if qualification is None:
        return
    existing = {str(value) for value in (await session.scalars(select(_qualification_records.c.id).where(
        _qualification_records.c.tenant_id == tenant, _qualification_records.c.space_id == str(space_id)))).all()}
    for record in qualification.records(tenant, space_id):
        if str(record["id"]) in existing:
            continue
        await session.execute(insert(_qualification_records).values(
            id=str(record["id"]), tenant_id=tenant, space_id=str(space_id),
            qualification_type=record["qualification_type"], started_at=record["started_at"],
            completed_at=record["completed_at"], status=record["status"], metrics=record["metrics"]))
        existing.add(str(record["id"]))


async def _gate_window(session: AsyncSession, tenant: str, space_id: UUID,
                       category: str, epoch: int | None = None, *, partition: str | None = None, isolated: bool = False
                       ) -> tuple[list[Issuance], dict[UUID, str], dict[UUID, Any]]:
    """Resolve the 100 latest category receipts and their finals at one statement snapshot."""
    from sqlalchemy import literal
    from jm_hosted.db.models import gold_decisions

    c = decisions.c
    g = gold_decisions.c
    gold_scope = [g.tenant_id == tenant, g.space_id == str(space_id), g.category == category]
    issued_scope = [c.tenant_id == tenant, c.space_id == str(space_id), c.category == category]
    if not isolated:
        boundary = await db_evidence_boundary(session, tenant, space_id)
        if boundary is not None:
            issued_scope.append(c.scored_at > boundary)
            gold_scope.append(g.scored_at > boundary)
    if isolated:
        reset = await session.scalar(select(spaces.c.scorer_reset_at).filter_by(tenant_id=tenant, id=str(space_id)))
        if reset is not None:
            issued_scope.append(c.scored_at > reset)
            gold_scope.append(g.scored_at > reset)
        issued_scope.append(c.partition_agent_id == partition)
    if epoch is not None:
        issued_scope.append(c.epoch == epoch)
        gold_scope.append(g.epoch == epoch)
    regular = select(c.receipt_id, c.scored_at, literal(False).label("is_gold")).where(*issued_scope)
    if not isolated or partition is None:
        population = regular.union_all(select(g.receipt_id, g.scored_at, g.is_gold).where(*gold_scope)).subquery()
    else:
        population = regular.subquery()
    window = select(population).order_by(
        population.c.scored_at.desc(), population.c.receipt_id.desc()).limit(100).cte("issued")
    o = observations.c
    final = select(o.receipt_id, o.verdict, o.evidence_source).where(
        o.verdict != "NO_LABEL", o.receipt_id.in_(select(window.c.receipt_id))).subquery()
    rows = await session.execute(select(window.c.receipt_id, window.c.scored_at, window.c.is_gold, final.c.verdict,
        final.c.evidence_source).select_from(window.outerjoin(final, final.c.receipt_id == window.c.receipt_id)))
    issued = []
    verdicts = {}
    sources = {}
    for receipt, stamp, is_gold, verdict, source in rows:
        key = UUID(receipt)
        issued.append(Issuance(key, category, stamp))
        if is_gold:
            verdicts[key] = "CONFIRM"
            sources[key] = "reported"
        elif verdict is not None:
            verdicts[key] = verdict
            sources[key] = source
    return issued, verdicts, sources


def _secret(settings: Settings, version: int) -> bytes:
    try:
        return settings.master_secret(version)
    except (KeyError, TypeError):
        raise HTTPException(503, "Historical integrity key unavailable") from None


def _checkpoint_secret(settings: Settings, row: Any) -> bytes:
    state = row["scorer_runtime"]
    if not isinstance(state, dict):
        raise HTTPException(503, "Scorer checkpoint unavailable")
    return _secret(settings, state.get("key_version", 1))


def _scorer(row: Any, tenant: str, secret: bytes) -> Any:
    config = SpaceCreate.model_validate(row["config"])
    scorer = build_scorer(config)
    _restore_scorer(scorer, row, tenant, secret)
    return scorer


def _restore_scorer(scorer: Any, row: Any, tenant: str, secret: bytes) -> None:
    expected_shape = list(tensor(scorer).shape)
    if row["engine_version"] != engine_version(row["config"].get("scorer_type", "profile")) or row["shape"] != expected_shape:
        raise HTTPException(503, "Scorer checkpoint shape or version invalid")
    state = row["scorer_runtime"]
    if state is None or row["checkpoint_mac"] is None:
        raise HTTPException(503, "Scorer checkpoint unavailable")
    try:
        restore(scorer, state, row["checkpoint_mac"], tenant, row["id"], row["revision"], secret)
        stored = np.asarray(row["tensor"], dtype=np.float64)
        if stored.size != tensor(scorer).size or not np.isfinite(stored).all() or not np.array_equal(stored, tensor(scorer).flatten(order="C")):
            raise ValueError("Tensor and checkpoint disagree")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(503, "Scorer checkpoint invalid") from None


def _score_pair(row: Any, config: SpaceCreate, tenant: str, secret: bytes,
                factors: Any, category_index: int) -> tuple[Any, str]:
    """Compute both rankings off the event loop from an isolated scorer."""
    scorer = build_scorer(config)
    cold_action = score_category(scorer, factors, category_index, config)[0].action
    _restore_scorer(scorer, row, tenant, secret)
    return score_category(scorer, factors, category_index, config), cold_action


def _decision(row: Any, tenant: str | None = None) -> OracleDecision:
    snapshot = open_snapshot(row.get("entity_snapshot"), tenant) if tenant is not None else None
    factors = tuple(snapshot.get("factor_vector", ())) if snapshot is not None else tuple(
        receipt_factors(row["factors"], str(row["tenant_id"]), str(row["receipt_id"])) or ())
    raw_factors = tuple(snapshot.get("raw_factor_vector") or factors) if snapshot is not None else factors
    return OracleDecision(tenant=row["tenant_id"], space_id=UUID(row["space_id"]),
                          receipt_id=UUID(row["receipt_id"]), reference_id=row["reference_id"],
                          scored_at=row["scored_at"].replace(tzinfo=timezone.utc) if row["scored_at"].tzinfo is None else row["scored_at"],
                          category=row["category"], factors=factors,
                          recommended_action=row["action"], cold_action=row["cold_action"],
                          confidence=row["score_response"]["confidence"],
                          entity_id=UUID(row["entity_id"]) if row.get("entity_id") else None,
                          entity_memory_id=row.get("entity_memory_id"),
                          snapshot_factors=factors if snapshot is not None else None,
                           raw_factors=raw_factors,
                          agent_id=UUID(row["agent_id"]) if row.get("agent_id") else None,
                          epoch=int(row.get("epoch") or 0))


def _entity_cache(request: Request) -> EntityCache:
    cache = getattr(request.app.state, "entity_cache", None)
    if cache is None:
        cache = EntityCache(enabled=bool(request.app.state.settings.entity_cache_enabled))
        request.app.state.entity_cache = cache
    return cache


async def _authoritative_entity_revisions(session: AsyncSession, tenant: str, space_id: UUID,
                                          entity_id: UUID) -> tuple[int, int | None]:
    row = (await session.execute(select(entities.c.revision, entities.c.space_id).where(
        entities.c.id == str(entity_id), entities.c.tenant_id == tenant))).mappings().first()
    if row is None or (row["space_id"] is not None and str(row["space_id"]) != str(space_id)):
        raise HTTPException(404, "Entity not found")
    map_revision = await session.scalar(select(entity_maps.c.revision).where(
        entity_maps.c.space_id == str(space_id)).order_by(entity_maps.c.revision.desc()).limit(1))
    return int(row["revision"] or 1), int(map_revision) if map_revision is not None else None


async def _cached_entity_snapshot(session: AsyncSession, request: Request, tenant: str,
                                  space_id: UUID, entity_id: UUID, category: str, config: SpaceCreate,
                                  provided_factors: dict[str, Any] | None
                                  ) -> tuple[EntitySnapshot, tuple[EntityCache, EntityCacheKey, int] | None]:
    cache = _entity_cache(request)
    if not cache.enabled:
        return (await load_db_snapshot(session, tenant=tenant, space_id=space_id, entity_id=entity_id,
                                       category=category, config=config, provided_factors=provided_factors), None)
    revision, map_revision = await _authoritative_entity_revisions(session, tenant, space_id, entity_id)
    epoch = cache.epoch(tenant, space_id, entity_id)
    key = EntityCacheKey(tenant, space_id, entity_id, revision, map_revision)
    snapshot = cache.get(key, scope_epoch=epoch)
    if snapshot is None:
        snapshot = await load_db_snapshot(session, tenant=tenant, space_id=space_id, entity_id=entity_id,
                                          category=category, config=config, provided_factors=provided_factors)
        key = EntityCacheKey(tenant, space_id, entity_id, snapshot.entity_revision, snapshot.map_revision)
        if not snapshot.linked:
            cache.put(key, snapshot, scope_epoch=epoch)
    return snapshot, (cache, key, epoch)


async def _revalidate_entity_snapshot(session: AsyncSession, snapshot: EntitySnapshot,
                                      context: tuple[EntityCache, EntityCacheKey, int], tenant: str,
                                      space_id: UUID) -> None:
    cache, key, epoch = context
    revision, map_revision = await _authoritative_entity_revisions(session, tenant, space_id, snapshot.entity_id)
    if revision != snapshot.entity_revision or map_revision != snapshot.map_revision or cache.epoch(*key.scope) != epoch:
        cache.invalidate(tenant, space_id, snapshot.entity_id)
        raise HTTPException(409, "Entity changed during scoring")


async def create_space(store: PostgresStore, tenant: str, payload: SpaceCreate, request: Request,
                       *, scorer: Any = None, transaction: AsyncSession | None = None) -> Space:
    if scorer is None:
        scorer = await asyncio.to_thread(build_scorer, payload)
    space_id = str(uuid4())
    initial = capture(scorer, 0)
    initial["key_version"] = request.app.state.settings.zdr_key_version
    async with (store.space_write(tenant) if transaction is None else nullcontext(transaction)) as session:
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())
        old = (await session.execute(select(spaces.c.id, spaces.c.config, spaces.c.evidence_policy, spaces.c.revision,
            spaces.c.created_at, spaces.c.effective_from, spaces.c.effective_until)
            .where(spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None), spaces.c.name == payload.name))).mappings().first()
        if old is not None:
            if (policy.space_from_row(dict(old)).config.model_dump(mode="json") != payload.model_dump(mode="json")
                    or old["evidence_policy"] != payload.evidence_policy):
                await policy.check_db(session, tenant, UUID(space_id), payload)
                raise HTTPException(409, "Conflicting space configuration")
            request.state.replay = True
            return policy.space_from_row(dict(old))
        await policy.check_db(session, tenant, UUID(space_id), payload)
        if not getattr(request.state, "rate_limit_exempt", False):
            await store.check_space_quota(session, tenant)
        created_at = server_now()
        await session.execute(insert(spaces).values(id=space_id, tenant_id=tenant, name=payload.name, created_at=created_at, first_gate_open_decisions=0,
            evidence_policy=payload.evidence_policy, scorer_type=payload.scorer_type,
            prototypes_per_category=payload.prototypes_per_category, effective_from=payload.effective_from, effective_until=payload.effective_until,
            config=payload.model_dump(mode="json", exclude={"effective_from", "effective_until"}), shape=list(tensor(scorer).shape),
            tensor_cold=tensor(scorer).flatten(order="C").tolist(), tensor=tensor(scorer).flatten(order="C").tolist(),
            revision=0, engine_version=engine_version(payload.scorer_type), scorer_runtime=initial,
            checkpoint_mac=mac(initial, tenant, space_id, request.app.state.settings.zdr_master_key.encode())))
        await session.execute(update(conservation_policy).where(conservation_policy.c.tenant_id == tenant)
            .values(seq=conservation_policy.c.seq + 1))
    return Space(id=UUID(space_id), created_at=created_at, config=payload, revision=0,
                 evidence_policy=payload.evidence_policy)


RESET_WARNING = "Gate reset: all categories now CLOSED. The space must re-earn its gate with the new scorer."


def scorer_change(config: SpaceCreate, payload: ScorerUpdate) -> tuple[SpaceCreate, bool]:
    count = payload.prototypes_per_category or config.prototypes_per_category
    reset = config.scorer_type != payload.scorer_type or (
        payload.scorer_type == "glvq" and count != config.prototypes_per_category)
    prior = config.prior
    cells = len(config.categories) * len(config.actions) * len(config.factors)
    if reset and prior is not None and len(prior) != cells:
        # An explicitly configured prototype prior belongs to its original geometry.
        prior = None
    if "prior" in payload.model_fields_set:
        if not reset and payload.prior != config.prior:
            raise HTTPException(422, "A new cold prior requires a scorer geometry change")
        prior = payload.prior
    allowed = {cells, cells * count} if payload.scorer_type == "glvq" else {cells}
    if prior is not None and len(prior) not in allowed:
        raise HTTPException(422, "Invalid prior length for scorer geometry")
    return config.model_copy(update=dict(scorer_type=payload.scorer_type,
        prototypes_per_category=count, prior=prior)), reset


async def change_scorer(store: PostgresStore, tenant: str, space_id: UUID, payload: ScorerUpdate,
                        request: Request) -> ScorerUpdateResult:
    async with store.space_write(tenant, exclusive=True) as session:
        scope = (spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None))
        row = (await session.execute(select(spaces).where(*scope).with_for_update())).mappings().first()
        if row is None:
            raise HTTPException(404, "Space not found")
        space = policy.space_from_row(dict(row))
        config, reset = scorer_change(space.config, payload)
        values: dict[str, Any] = dict(config=config.model_dump(mode="json", exclude={"effective_from", "effective_until"}),
                      scorer_type=config.scorer_type, prototypes_per_category=config.prototypes_per_category)
        if reset:
            stamp = server_now()
            scorer = build_scorer(config)
            space.revision += 1
            initial = capture(scorer, space.revision)
            settings = request.app.state.settings
            initial["key_version"] = settings.zdr_key_version
            weights = tensor(scorer)
            values.update(shape=list(weights.shape), tensor=weights.ravel().tolist(), tensor_cold=weights.ravel().tolist(),
                          revision=space.revision, engine_version=engine_version(config.scorer_type), scorer_runtime=initial,
                          checkpoint_mac=mac(initial, tenant, str(space_id), _secret(settings, settings.zdr_key_version)),
                          scorer_reset_at=stamp, first_gate_open_decisions=0)
            await session.execute(partitions.parts.delete().filter_by(tenant_id=tenant, space_id=str(space_id)))
            await audit_append(session, tenant, "SCORER_CHANGE", object_id=str(space_id), occurred_at=stamp)
            for category in config.categories:
                previous = await session.scalar(select(graduation_ledger.c.new_level).filter_by(
                    tenant_id=tenant, space_id=str(space_id), category_id=category).order_by(
                    graduation_ledger.c.timestamp.desc(), graduation_ledger.c.id.desc()).limit(1))
                if previous in (None, "SHADOW"):
                    continue
                await session.execute(insert(graduation_ledger).values(id=str(uuid4()), tenant_id=tenant,
                    space_id=str(space_id), category_id=category, previous_level=previous,
                    new_level="SHADOW", timestamp=stamp, trigger="admin_override",
                    evidence_json={"previous_scorer_type": space.config.scorer_type, "scorer_type": config.scorer_type,
                                   "prototypes_per_category": config.prototypes_per_category}))
        if config != space.config:
            await session.execute(update(spaces).where(*scope).values(**values))
        space.config = config
        return ScorerUpdateResult(**space.model_dump(), warning=RESET_WARNING if reset else None)


async def list_spaces(store: PostgresStore, tenant: str, limit: int, cursor: UUID | None = None,
                      as_of: date | None = None) -> SpacePage:
    rows = await store.list_spaces(tenant, limit=limit + 1, after=cursor, as_of=as_of)
    return SpacePage(items=[policy.space_from_row(row) for row in rows[:limit]],
                     next_cursor=str(rows[limit - 1]["id"]) if len(rows) > limit else None)


async def _begin_gate_snapshot(session: AsyncSession) -> None:
    if session.get_bind().dialect.name == "postgresql":
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    else:
        await session.execute(text("BEGIN"))


async def _space_gate(session: AsyncSession, tenant: str, space: Space, request: Request | None) -> GateView:
    active = await get_active_epoch(session, str(space.id))
    categories = []
    for name in space.config.categories:
        window, finals, sources = await _gate_window(session, tenant, space.id, name, active["epoch"] if active else None)
        closed = await _durable_gate_closure(session, request, tenant, space.id, name) if request is not None else False
        categories.append(category_gate(name, window, finals, sources, forced_closed=closed,
                                        empty_basis="attested" if space.evidence_policy == "attested_only" else "reported"))
    return GateView(revision=space.revision, categories=categories)


async def gate(store: PostgresStore, tenant: str, space_id: UUID, request: Request | None = None) -> GateView:
    async with store.sessions() as session:
        await _begin_gate_snapshot(session)
        row = (await session.execute(select(spaces.c.id, spaces.c.config, spaces.c.revision, spaces.c.evidence_policy,
                                            spaces.c.effective_from, spaces.c.effective_until).where(
            spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None), spaces.c.id == str(space_id)))).mappings().first()
        if row is None:
            raise HTTPException(404, "Space not found")
        return await _space_gate(session, tenant, policy.space_from_row(dict(row)), request)


async def routed_space(store: PostgresStore, tenant: str, day: date, request: Request) -> RoutedSpace:
    async with store.sessions() as session:
        await _begin_gate_snapshot(session)
        space = await policy.resolve_db(session, tenant, day)
        gate_view = await _space_gate(session, tenant, space, request)
        return RoutedSpace(**space.model_dump(), gate=gate_view)


async def score(store: PostgresStore, tenant: str, space_id: UUID, payload: ScoreIn,
                request_key: UUID, request: Request, *, as_of: date | None = None) -> Score:
    debug = debug_enabled()
    started = perf_counter()
    _score_debug(debug, started, "entry")
    settings: Settings = request.app.state.settings
    version = settings.zdr_key_version
    _score_debug(debug, started, "transaction_wait_begin")
    trace("FLOWS before=space_write")
    async with store.space_write(tenant) as session:
        trace("FLOWS inside=space_write")
        _score_debug(debug, started, "transaction_open")
        if settings.jm_v3_agents or settings.jm_v3_propagation or str(space_id) in settings.jm_v3_act_spaces:
            from jm_hosted.entities.relationships import lock_graph
            await lock_graph(session,tenant,writing=False)
            await session.scalar(select(spaces.c.id).where(spaces.c.tenant_id==tenant,spaces.c.id==str(space_id)).with_for_update())
        tenant_row = (await session.execute(select(tenants.c.id, tenants.c.zdr)
            .where(tenants.c.id == tenant))).mappings().first()
        _score_debug(debug, started, "tenant_query")
        if tenant_row is None:
            raise HTTPException(404, "Tenant not found")
        row = (await session.execute(select(*(c for c in spaces.c if c.name != "tensor_cold")).where(spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None),
                                                        spaces.c.id == str(space_id)))).mappings().first()
        _score_debug(debug, started, "space_query")
        if row is None:
            raise HTTPException(404, "Space not found")
        active = await get_active_epoch(session, str(space_id))
        active_epoch_number = int(active["epoch"]) if active is not None else None
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        config = SpaceCreate.model_validate(row["config"])
        persistent_entity_id = _persistent_uuid(payload.entity_id)
        memory_entity_id = None if persistent_entity_id is not None else (payload.entity_id if isinstance(payload.entity_id, str) else None)
        if payload.category not in config.categories:
            raise HTTPException(422, "Unknown category")
        claimed = str(payload.agent_id) if payload.agent_id else None
        actor = await partitions.actor(session,tenant,str(space_id),getattr(request.state,"key_id",None),
            claimed,payload.category,enabled=settings.jm_v3_agents)
        if actor and tenant_row["zdr"]:
            raise HTTPException(403,"Agent partitions unavailable for ZDR")
        incoming = {} if tenant_row["zdr"] or actor or not feature_gate.check(access_plan(request), "chaining") else await decision_chaining.db_inputs(
            session, tenant, space_id, payload.reference.reference_id, config)
        supplied = {**(payload.factors or {}), **incoming} if incoming else payload.factors
        raw_factors: np.ndarray | None = None
        if supplied is not None:
            try:
                raw_factors = vector(config, supplied)
            except (TypeError, ValueError):
                raise HTTPException(422, "Invalid factors") from None
        entity_snapshot = None
        cache_context: tuple[EntityCache, EntityCacheKey, int] | None = None
        if persistent_entity_id is not None:
            from jm_hosted.entities.relationships import lock_graph
            await lock_graph(session, tenant, writing=False)
            if bool(tenant_row["zdr"]):
                raise HTTPException(403, "Persistent entities are unavailable for this tenant")
            if incoming:
                # The cache key omits the business reference. A chain overlay belongs
                # only to this receipt, even when the host reuses an entity across cases.
                entity_snapshot = await load_db_snapshot(session, tenant=tenant, space_id=space_id,
                    entity_id=persistent_entity_id, category=payload.category, config=config, provided_factors=supplied)
                values = dict(zip(config.factors, entity_snapshot.factor_vector, strict=True))
                entity_snapshot = replace(entity_snapshot, factor_vector=tuple(vector(config, {**values, **incoming})))
            else:
                entity_snapshot, cache_context = await _cached_entity_snapshot(
                    session, request, tenant, space_id, persistent_entity_id, payload.category, config, payload.factors)
            if raw_factors is not None:
                entity_snapshot = replace(entity_snapshot, raw_factor_vector=tuple(float(x) for x in raw_factors))
            factors = np.asarray(entity_snapshot.factor_vector, dtype=np.float64)
        else:
            if supplied is None:
                raise HTTPException(422, "Factors are required without an entity")
            try:
                factors = vector(config, supplied)
            except (TypeError, ValueError):
                raise HTTPException(422, "Invalid factors") from None
            raw_factors = factors
        _score_debug(debug, started, "factors_ready")
        zdr = bool(tenant_row["zdr"])
        def request_digest(key_version: int) -> str:
            if zdr:
                return compute_commitment(tenant, space_id, request_key, payload, key_version,
                                          tenant_secret=_secret(settings, key_version), factor_order=config.factors)
            return hashlib.sha256(json.dumps(payload.model_dump(mode="json", exclude_none=True), sort_keys=True, allow_nan=False).encode()).hexdigest()

        if actor:
            await partitions.check_inputs(session, tenant, str(space_id), actor, entity_snapshot, payload.factors)
        def matches_request(saved: Any) -> bool:
            issued_task = str(payload.task_id) if payload.task_id else None
            return (saved["score_response"].get("task_id") == issued_task and
                    saved["request_hash"] == request_digest(saved["mac_key_version"]))

        old = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                                                            decisions.c.space_id == str(space_id),
                                                            decisions.c.request_key == str(request_key)))).mappings().first()
        _score_debug(debug, started, "idempotency_query")
        if old is not None:
            if as_of is not None:
                await policy.confirm_route(session, tenant, as_of, space_id)
            if not matches_request(old):
                raise HTTPException(409, "Conflicting request replay")
            request.state.replay = True
            return Score.model_validate(old["score_response"])
        part = None
        trace("FLOWS before=scorer_init")
        if actor:
            part,prior,live = await partitions.partition(session,config,actor,active,
                entity_snapshot.map_revision if entity_snapshot else None,settings,create=True)
            axis = config.categories.index(payload.category)
            ranked,cold = score_category(live,factors,axis,config),score_category(prior,factors,axis,config)[0].action
        else:
            # Do not hold the lifecycle advisory lock while GAE constructs and
            # restores the scorer.  On PostgreSQL this used to keep a shared
            # transaction lock open for the entire CPU path, allowing an
            # erasure/transfer fence to make every first score wait for the
            # database lock timeout.  Re-acquire the shared fence before the
            # subsequent gate reads.  SQLite gets its writer reservation back
            # through the same BEGIN IMMEDIATE behavior used by space_write.
            _score_debug(debug, started, "scorer_init_begin")
            await session.commit()
            ranked, cold = await asyncio.to_thread(_score_pair, row, config, tenant, _checkpoint_secret(settings, row),
                                                  factors, config.categories.index(payload.category))
            if store.engine.dialect.name == "sqlite":
                await store.reserve_sqlite_writer(session)
            else:
                await lock_lifecycle(session, tenant)
            _score_debug(debug, started, "scorer_init_end")
        window, finals, _ = await _gate_window(session, tenant, space_id, payload.category,
                                               active_epoch_number)
        _score_debug(debug, started, "gate_read")
        gate = category_gate(payload.category, window, finals, forced_closed=await _durable_gate_closure(
            session, request, tenant, space_id, payload.category))
        confirmed = sum(value == "CONFIRM" for value in finals.values())
        act_enabled = str(space_id) in settings.jm_v3_act_spaces
        tier = autonomy(gate,confirmed,act_enabled)
        if actor:
            issued,verified,basis = await _gate_window(session,tenant,space_id,payload.category,active_epoch_number,
                partition=claimed,isolated=True)
            ag = category_gate(payload.category,issued,verified,basis)
            agent_tier = autonomy(ag,sum(v=="CONFIRM" for v in verified.values()),act_enabled)
            if ag.verified < actor["gate_overrides"].get(payload.category,20):
                agent_tier = "SHADOW"
            tier = min((tier,agent_tier),key=("SHADOW","PROPOSE","ACT").index)
        receipt = str(uuid4())
        entity_offset = 0.0
        entity_stats = None
        if memory_entity_id is not None:
            memory: EntityMemoryStore = request.app.state.entity_memory
            entity_offset = await memory.get_offset(space_id, memory_entity_id)
            stats = await memory.get_stats(space_id, memory_entity_id)
            if stats is not None:
                entity_stats = {"count": stats.count, "mean": stats.mean}
            if entity_offset:
                ranked[0] = ranked[0].model_copy(update={"probability": max(0.0, min(1.0, ranked[0].probability + entity_offset))})
        result = Score(task_id=payload.task_id, propagated_factors=incoming, receipt_id=UUID(receipt), action=ranked[0].action, ranked=ranked,
                       confidence=ranked[0].probability, category=payload.category, tier=tier,
                       revision=part["scorer_revision"] if part else row["revision"], entity_offset=entity_offset,
                       entity_count=int(entity_stats["count"]) if entity_stats else 0, entity_stats=entity_stats)
        # Verification takes the space row before the tenant audit lock. A
        # score can itself open the gate by evicting old evidence, so use the
        # same lock order only while the first opening is still unrecorded.
        track_opening = bool(gate.verified and row["first_gate_open_decisions"] == 0)
        # Serialize pilot issuance with policy changes before taking the tenant lock.
        if track_opening or (row["expertise_policy"] or {}).get("enabled"):
            ordinal = await session.scalar(select(spaces.c.first_gate_open_decisions).where(
                spaces.c.tenant_id == tenant, spaces.c.id == str(space_id)).with_for_update(key_share=True))
            track_opening = track_opening and ordinal == 0
        # Audit, quota, and month-close share a tenant fence. Hold it only for
        # the commit tail; centroid scoring above uses plain reads.
        await session.execute(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())
        if as_of is not None:
            await policy.confirm_route(session, tenant, as_of, space_id)
        _score_debug(debug, started, "commit_tail_begin")
        live_space = (await session.execute(select(spaces.c.scorer_reset_at, spaces.c.expertise_policy).where(
            spaces.c.id == str(space_id), spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None)))).first()
        if live_space is None:
            raise HTTPException(404, "Space not found")
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        old = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
            decisions.c.space_id == str(space_id), decisions.c.request_key == str(request_key)))).mappings().first()
        if old is not None:
            if not matches_request(old):
                raise HTTPException(409, "Conflicting request replay")
            request.state.replay = True
            return Score.model_validate(old["score_response"])
        # A scorer switch may have committed while the CPU ranking ran outside the transaction.
        if live_space.scorer_reset_at != row["scorer_reset_at"]:
            raise HTTPException(409, "Scorer changed during scoring; retry the decision")
        if incoming:
            if incoming != await decision_chaining.db_inputs(session, tenant, space_id, payload.reference.reference_id, config):
                raise HTTPException(409, "Chain snapshot changed during scoring")
            if entity_snapshot is not None:
                revisions = await _authoritative_entity_revisions(session, tenant, space_id, entity_snapshot.entity_id)
                if revisions != (entity_snapshot.entity_revision, entity_snapshot.map_revision):
                    raise HTTPException(409, "Entity changed during scoring")
        if entity_snapshot is not None and cache_context is not None:
            await _revalidate_entity_snapshot(session, entity_snapshot, cache_context, tenant, space_id)
        snapshot = await usage_snapshot(session, tenant, now)
        effective_plan = "enterprise" if getattr(request.state, "rate_limit_exempt", False) else snapshot.plan
        if as_of is not None:
            feature_gate.require(effective_plan, "policy_routing")
        if memory_entity_id is not None:
            feature_gate.require(effective_plan, "entity_memory")
            cap = feature_gate.entity_limit(effective_plan)
            if cap is not None:
                scoped_ids = select(decisions.c.entity_memory_id).where(
                    decisions.c.tenant_id == tenant, decisions.c.space_id == str(space_id),
                    decisions.c.entity_memory_id.is_not(None)).distinct().subquery()
                total, exists = (await session.execute(select(func.count(), func.count().filter(
                    scoped_ids.c.entity_memory_id == memory_entity_id)).select_from(scoped_ids))).one()
                if not exists and total >= cap:
                    raise HTTPException(403, {"error": "entity_limit_reached", "required_tier": "pro",
                                              "upgrade_url": "/jm/brain/#pricing"})
        if snapshot.account_status == "past_due":
            raise HTTPException(402, "Account past due")
        decision_insert = cast(Any, pg_insert(decisions) if store.engine.dialect.name == "postgresql"
                               else sqlite_insert(decisions))
        task = (await task_tracking.for_decision(request, session, tenant, space_id, payload.task_id, allow_create=True)
                if payload.task_id else None)
        stored_factors = (null() if zdr else seal_receipt_factors(factors.tolist(), tenant, str(receipt))
                          if entity_snapshot is not None else factors.tolist())
        inserted = (await session.execute(decision_insert.values(
            receipt_id=receipt, space_id=str(space_id), tenant_id=tenant,
            task_id=str(payload.task_id) if payload.task_id else None,
            expertise_source=(expertise.attribution(expertise.Policy.model_validate(live_space.expertise_policy),
                              expertise.issuer(request, tenant)) if live_space.expertise_policy and not zdr else None),
            request_key=str(request_key), request_hash=request_digest(version), mac_key_version=version,
            reference_id=payload.reference.reference_id, reference_tags=payload.reference.reference_tags,
            category=payload.category, factors=stored_factors, tenant_zdr=zdr,
            entity_id=str(persistent_entity_id) if persistent_entity_id is not None else None,
            entity_memory_id=memory_entity_id,
            agent_id=str(payload.agent_id) if payload.agent_id is not None else None,
            partition_agent_id=claimed if actor else None,
            entity_snapshot=seal_snapshot(entity_snapshot, tenant) if entity_snapshot is not None else None,
            entity_map_revision=part["map_revision"] if part else (entity_snapshot.map_revision if entity_snapshot else None),
            epoch=active_epoch_number if active_epoch_number is not None else 0,
            epoch_id=str(active["id"]) if entity_snapshot is not None and active is not None else None,
            action=result.action, cold_action=cold, score_response=result.model_dump(mode="json"),
            revision=result.revision, scored_at=now).on_conflict_do_nothing(
                index_elements=["space_id", "request_key"]).returning(decisions.c.receipt_id))).scalar_one_or_none()
        if inserted is None:
            old = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                decisions.c.space_id == str(space_id), decisions.c.request_key == str(request_key)))).mappings().one()
            if not matches_request(old):
                raise HTTPException(409, "Conflicting request replay")
            request.state.replay = True
            return Score.model_validate(old["score_response"])
        tier_committed = await budget.charge(session,tenant,str(space_id),receipt,now)
        if task:
            await task_tracking.advance(request, session, tenant, task, issued=True)
        result = result.model_copy(update={"tier":tier_committed})
        if part:
            await session.execute(update(partitions.parts).where(partitions.parts.c.id==part["id"])
                .values(issued_count=partitions.parts.c.issued_count+1))
        if entity_snapshot and entity_snapshot.dependencies:
            from jm_hosted.db.models import entity_dependencies
            await session.execute(insert(entity_dependencies), [
                dict(receipt_id=receipt, edge_id=edge, tenant_id=tenant, source_id=peer,
                     source_revision=revision, edge_revision=1) for edge, peer, revision in entity_snapshot.dependencies])
        if entity_snapshot:
            await integration.record_lineage(session, tenant, str(space_id), receipt,
                {str(entity_snapshot.entity_id), *(source for _, source, _ in entity_snapshot.dependencies)})
        if persistent_entity_id is not None:
            await session.execute(insert(entity_timeline).values(
                id=str(uuid4()), entity_id=str(persistent_entity_id), receipt_id=receipt, event_type="scored",
                event_data={"receipt_id": receipt, "category": payload.category},
                source="api", created_at=now))
        plan = await initialize_month(
            session, tenant, now, plan=snapshot.plan, scored=1,
            decision_limit_exempt=getattr(request.state, "rate_limit_exempt", False),
        )
        await session.execute(update(billing_accounts).where(
            billing_accounts.c.tenant_id == tenant, billing_accounts.c.pending_plan == plan,
            billing_accounts.c.effective_at <= now,
            (billing_accounts.c.paddle_subscription_id.is_(None) | (billing_accounts.c.pending_plan != "free")),
            billing_accounts.c.account_status != "pending_checkout").values(pending_plan=None, effective_at=None))
        # A newly issued, still-unverified receipt can lower coverage or evict
        # verified evidence even when no verification is submitted.
        if gate.verified:
            issued, current_finals, sources = await _gate_window(session, tenant, space_id,
                                                                  payload.category, active_epoch_number)
            post_issue = category_gate(payload.category, issued, current_finals, sources,
                forced_closed=await _durable_gate_closure(session, request, tenant, space_id, payload.category))
            if track_opening and post_issue.status == "OPEN":
                await observe_db_opening(session, tenant, space_id)
            await append_db_transition(session, tenant, space_id, payload.category, post_issue,
                                       sum(v == "CONFIRM" for v in current_finals.values()),
                                       act_enabled, UUID(receipt), None, False)
        await audit_append(session, tenant, "SCORE", object_id=receipt, tenant_locked=True)
        _score_debug(debug, started, "response")
        return result


async def verify(store: PostgresStore, tenant: str, space_id: UUID, payload: VerifyIn,
                 request: Request, *, pending_review: bool = False) -> Verification:
    settings: Settings = request.app.state.settings
    version = settings.zdr_key_version
    drift_record: tuple[float, str, str | None] | None = None
    committed_response: Verification | None = None
    async with store.space_write(tenant) as session:
        from jm_hosted.entities.relationships import lock_graph
        # Take the topology fence before source-space and audit locks. Entity
        # erasure cannot retire a target while a verified handoff writes it.
        await lock_graph(session, tenant, writing=settings.jm_v3_propagation)
        space = (await session.execute(select(*(c for c in spaces.c if c.name != "tensor_cold")).where(spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None),
                                                          spaces.c.id == str(space_id)).with_for_update(
                                                              key_share=True))).mappings().first()
        if space is None:
            raise HTTPException(404, "Space not found")
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        config = SpaceCreate.model_validate(space["config"])
        row = (await session.execute(select(decisions).where(decisions.c.tenant_id == tenant,
                                                          decisions.c.space_id == str(space_id),
                                                          decisions.c.receipt_id == str(payload.receipt_id)))).mappings().first()
        if row is None:
            raise HTTPException(404, "Receipt not found")
        active = await get_active_epoch(session, str(space_id))
        active_epoch_number = int(active["epoch"]) if active is not None else None
        partition_id = row["partition_agent_id"]
        if getattr(request.state,"key_role",None)=="owner" and partition_id:
            actor = (await session.execute(select(partitions.registry).filter_by(tenant_id=tenant,space_id=str(space_id),
                agent_id=partition_id))).mappings().first()
            if not settings.jm_v3_agents or not actor:
                raise HTTPException(403,"Partition verification unavailable")
        else:
            actor = await partitions.actor(session,tenant,str(space_id),getattr(request.state,"key_id",None),
                partition_id,row["category"],enabled=settings.jm_v3_agents,verify=True)
        decision = _decision(row, tenant)
        evidence, evidence_source = resolve_evidence(request, decision, config.oracle_policy, payload,
                                                     space["evidence_policy"])
        if evidence.observed_at != payload.observed_at or precedes_receipt(payload.observed_at, decision.scored_at):
            raise HTTPException(422, "Observation time is invalid")
        if payload.executed_action not in config.actions:
            raise HTTPException(422, "Unknown action")
        request_fields = payload.model_dump(mode="json", exclude={"factors", "signed_evidence"})
        if payload.task_id is None:
            request_fields.pop("task_id")
        if payload.outcome_quality is None:
            request_fields.pop("outcome_quality", None)  # Preserve the digest of pre-036 evidence.
        if payload.factors is not None:
            try:
                supplied = ScoreIn(reference=Reference(reference_id=row["reference_id"],
                                                       reference_tags=row["reference_tags"]),
                                   category=row["category"], factors=payload.factors)
                request_fields["factors_commitment"] = compute_commitment(
                    tenant, space_id, row["request_key"], supplied, row["mac_key_version"],
                    tenant_secret=_secret(settings, row["mac_key_version"]), factor_order=config.factors)
            except ValueError:
                raise HTTPException(409, "Factor commitment mismatch") from None
        evidence_fields = {"tenant": evidence.tenant, "receipt_id": str(evidence.receipt_id),
                           "reference_id": evidence.reference_id, "evidence_id": evidence.evidence_id,
                           "observed_at": evidence.observed_at.isoformat(), "state": evidence.state,
                           "successful_action": evidence.successful_action}
        evidence_dict = {"request": request_fields, "evidence_source": evidence_source, "evidence": evidence_fields}
        request_fields["observed_at"] = payload._legacy_observed_at.replace("+00:00", "Z")
        if evidence.legacy_observed_at is not None:
            evidence_fields["observed_at"] = evidence.legacy_observed_at
        legacy_digest = hashlib.sha256(json.dumps(evidence_dict, sort_keys=True).encode()).hexdigest()
        instant = payload.observed_at.astimezone(timezone.utc).isoformat()
        request_fields["observed_at"] = instant.replace("+00:00", "Z")
        evidence_fields["observed_at"] = instant
        digest = hashlib.sha256(json.dumps(evidence_dict, sort_keys=True).encode()).hexdigest()
        old = (await session.execute(select(observations).where(observations.c.receipt_id == str(payload.receipt_id),
                                                                observations.c.evidence_id == payload.evidence_id))).mappings().first()
        if old is not None:
            if old["evidence_hash"] != digest:
                if old["evidence_hash"] != legacy_digest:
                    raise HTTPException(409, "Conflicting evidence replay")
                await session.execute(update(observations).where(observations.c.id == old["id"]).values(evidence_hash=digest))
            request.state.replay = True
            return Verification.model_validate(old["response"])
        if space["scorer_reset_at"] is not None and row["scored_at"] <= space["scorer_reset_at"]:
            raise HTTPException(409, "Receipt belongs to a previous scorer")
        if pending_review:
            from jm_hosted.feedback.reviews import events as feedback_events
            c = feedback_events.c
            corrected = await session.scalar(select(c.id).where(
                c.tenant_id == tenant, c.space_id == str(space_id),
                c.receipt_id == str(payload.receipt_id), c.feedback_type == "explicit_correction").limit(1))
            if corrected is not None:
                raise HTTPException(409, "Correction already recorded for this receipt")
        prior = (await session.execute(select(observations.c.id).where(
            observations.c.receipt_id == str(payload.receipt_id), observations.c.verdict != "NO_LABEL"))).first()
        if prior is not None:
            raise HTTPException(409, "Final judgment already exists")
        issued_task = UUID(str(row["task_id"])) if row["task_id"] else None
        task_id = task_tracking.review_task(issued_task, payload.task_id)
        try:
            verdict, resolved = adjudicate(decision, evidence, payload.executed_action, now)
        except ValueError:
            raise HTTPException(422, "Evidence is not valid for this receipt") from None
        raw_category = learning_category(decision)
        window_rows, finals, sources = await _gate_window(
            session, tenant, space_id, raw_category,
            active_epoch_number)
        if verdict != "NO_LABEL":
            finals[payload.receipt_id] = verdict
            sources[payload.receipt_id] = evidence_source
        forced_closed = await _durable_gate_closure(session, request, tenant, space_id, raw_category)
        current_gate = category_gate(raw_category, window_rows, finals,
                                     sources, forced_closed=forced_closed,
                                     empty_basis="attested" if space["evidence_policy"] == "attested_only"
                                     else "reported")
        epoch_matches = int(row["epoch"] or 0) == (active_epoch_number or 0) and (
            row["entity_id"] is None or active_epoch_number is not None)
        partition_row = None
        agent_scorer = None
        if actor:
            epoch_matches = (active_epoch_number==row["epoch"] and actor["status"]=="active"
                             and decision.category in actor["allowed_categories"])
            window_rows, finals, sources = await _gate_window(session,tenant,space_id,raw_category,
                row["epoch"],partition=partition_id,isolated=True)
            if verdict!="NO_LABEL":
                finals[payload.receipt_id],sources[payload.receipt_id] = verdict,evidence_source
            agent_gate = category_gate(raw_category, window_rows, finals, sources,
                                       forced_closed=forced_closed)
            if epoch_matches:
                partition_row,_,agent_scorer = await partitions.partition(session,config,actor,active,
                    row["entity_map_revision"],settings,create=False)
        learned = (verdict != "NO_LABEL" and any(issued.receipt_id == payload.receipt_id for issued in window_rows)
                   and current_gate.status == "OPEN" and epoch_matches)
        if actor:
            learned = learned and agent_gate.status=="OPEN" and agent_gate.verified>=actor["gate_overrides"].get(decision.category,20)
        revision = partition_row["scorer_revision"] if partition_row else space["revision"]
        if learned:
            if row["tenant_zdr"]:
                if payload.factors is None:
                    raise HTTPException(400, "Original factors required")
                original = ScoreIn(reference=Reference(reference_id=row["reference_id"],
                                                       reference_tags=row["reference_tags"]),
                                   category=row["category"], factors=payload.factors,
                                   entity_id=UUID(row["entity_id"]) if row["entity_id"] else None)
                if not verify_commitment(row["request_hash"], tenant, space_id, row["request_key"], original,
                                         row["mac_key_version"], tenant_secret=_secret(settings, row["mac_key_version"]), factor_order=config.factors):
                    raise HTTPException(409, "Factor commitment mismatch")
                factors = vector(config, payload.factors)
            else:
                factors = np.asarray(learning_factors(decision), dtype=np.float64)
            scorer = agent_scorer if partition_row else _scorer(space, tenant, _checkpoint_secret(settings, space))
            learn_category(scorer, config, factors, category_index=config.categories.index(raw_category),
                          action_index=config.actions.index(decision.recommended_action),
                          correct=verdict == "CONFIRM",
                          gt_action_index=config.actions.index(resolved) if resolved is not None else None,
                          confidence=decision.confidence)
            if partition_row:
                revision = await partitions.learn(session,partition_row,scorer,settings)
            else:
                revision += 1
                state = capture(scorer, revision)
                state["key_version"] = version
                await session.execute(update(spaces).where(spaces.c.tenant_id == tenant, spaces.c.deleted_at.is_(None),
                                                           spaces.c.id == str(space_id))
                                      .values(revision=revision, tensor=tensor(scorer).flatten(order="C").tolist(),
                                              scorer_runtime=state, checkpoint_mac=mac(state, tenant, str(space_id), _secret(settings, version))))
        entity_alert = None
        if verdict != "NO_LABEL" and row["entity_memory_id"] is not None and payload.outcome_quality is not None:
            entity_stats = await request.app.state.entity_memory.update_in_session(
                session, space_id, row["entity_memory_id"], payload.outcome_quality)
            shift = EntityStepChangeDetector().evaluate(entity_stats.entity_id, entity_stats.qualities)
            if shift.shifted:
                entity_alert = asdict(shift)
        if verdict != "NO_LABEL":
            quality = payload.outcome_quality
            if quality is None:
                quality = 1.0 if verdict == "CONFIRM" else 0.0
            drift_record = (quality, decision.category, row["entity_memory_id"])
        response = Verification(receipt_id=payload.receipt_id, evidence_id=payload.evidence_id, entity_alert=entity_alert,
                                outcome_quality=payload.outcome_quality,
                                verdict=verdict, resolved_action=resolved, gate=current_gate,
                                learned=learned, revision=revision, evidence_source=evidence_source)
        observation_id = str(uuid4())
        # Appending audit first keeps the observation's ledger trigger from
        # holding the space advisory fence while a verification is paused.
        # All writes still commit or roll back as one transaction.
        following = None
        if learned:
            following = ("CENTROID_UPDATE", str(space_id))
        elif verdict != "NO_LABEL":
            following = ("GATE_HOLD", str(payload.receipt_id))
        await audit_append(session, tenant, "VERIFY", object_id=str(payload.receipt_id), following=following)
        if task_id:
            task = await task_tracking.for_decision(request, session, tenant, space_id, task_id)
            if issued_task is None:
                await session.execute(update(decisions).where(decisions.c.receipt_id == str(payload.receipt_id))
                                      .values(task_id=str(task.id)))
            await task_tracking.advance(request, session, tenant, task, issued=issued_task is None, verdict=verdict)
        if current_gate.status == "OPEN" and space["first_gate_open_decisions"] == 0:
            await observe_db_opening(session, tenant, space_id)
        if learned and not row["tenant_zdr"] and partition_id is None:
            await decision_chaining.propagate(request, session, tenant, config, decision, payload, response)
        await session.execute(insert(observations).values(id=observation_id, receipt_id=str(payload.receipt_id),
            evidence_id=payload.evidence_id, evidence_hash=digest, observed_at=payload.observed_at,
            verified_at=now, oracle_version=config.oracle_policy, verdict=verdict,
            evidence_source=evidence_source,
            executed_action=payload.executed_action, resolved_action=resolved,
            response=response.model_dump(mode="json"), epoch=int(row["epoch"] or 0)))
        if verdict != "NO_LABEL" and decision.entity_id and row["expertise_source"] not in (None, "untrusted"):
            await expertise.latch(session, tenant, space_id, expertise.Policy.model_validate(space["expertise_policy"]),
                                  decision.entity_id)
        if (config.brain and config.brain.enabled and verdict != "NO_LABEL" and epoch_matches
                and evidence_source == "attested" and payload.outcome_quality is not None
                and not row["tenant_zdr"] and not getattr(request.state, "zdr", False)
                and (partition_id is None or actor is not None)):
            brain = JMBrain(config.brain.k, session=session, epoch=active_epoch_number or 0, partition=partition_id)
            await brain.on_decision_verified(tenant_id=tenant, space_id=str(space_id), receipt_id=str(payload.receipt_id),
                factors=dict(zip(config.factors, decision.factors, strict=True)), executed_action=payload.executed_action,
                outcome_quality=payload.outcome_quality, category=decision.category, epoch=decision.epoch, partition=partition_id)
        if verdict != "NO_LABEL":
            regime_events_detected = record_verification(request, tenant, space_id, decision, verdict,
                                                         payload.executed_action)
            await _persist_regime_events(session, tenant, space_id, regime_events_detected)
            await _reconstruct_regime_events(session, request, tenant, space_id, decision.category)
            await _persist_qualification_state(session, request, tenant, space_id)
            if partition_row:
                await session.execute(update(partitions.parts).where(partitions.parts.c.id==partition_row["id"])
                    .values(verified_count=partitions.parts.c.verified_count+1))
            await budget.refresh(session,tenant,str(space_id),row["category"])
            if not actor or epoch_matches:
                await integration.final(session,settings,row,observation_id,verdict,resolved)
        closed = await _durable_gate_closure(session, request, tenant, space_id, decision.category)
        await append_db_transition(session, tenant, space_id, decision.category, current_gate,
                                   round((current_gate.q or 0.0) * current_gate.verified),
                                   str(space_id) in settings.jm_v3_act_spaces, payload.receipt_id,
                                   "regime_shift" if closed else None, closed)
        if verdict != "NO_LABEL" and row["entity_id"]:
            await create_final_hook(
                session, tenant_id=tenant, space_id=str(space_id), entity_id=str(row["entity_id"]),
                epoch=int(row["epoch"] or 0), hook_type="final_observation",
                receipt_id=str(payload.receipt_id), observation_id=observation_id,
                source_watermark=payload.observed_at,
                payload={"verdict": verdict, "resolved_action": resolved, "evidence_id": payload.evidence_id},
                applies_to_epoch=epoch_matches)
        if row["entity_id"]:
            await session.execute(insert(entity_timeline).values(
                id=str(uuid4()), entity_id=str(row["entity_id"]), receipt_id=str(payload.receipt_id), event_type="verified",
                event_data={"receipt_id": str(payload.receipt_id), "verdict": verdict,
                            "evidence_id": payload.evidence_id},
                source="api", created_at=now))
        if verdict != "NO_LABEL":
            # audit_append has acquired the tenant lock. Choose the month under that fence.
            billed_at = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
            await initialize_month(session, tenant, billed_at, verified=1)
            if session.get_bind().dialect.name == "postgresql":
                matches: ColumnElement[bool] = webhook_configs.c.events.bool_op("?")(verdict)
            else:
                events = func.json_each(webhook_configs.c.events).table_valued("value")
                matches = select(events.c.value).where(events.c.value == verdict).exists()
            matching = select(webhook_configs.c.id).where(webhook_configs.c.space_id == str(space_id),
                webhook_configs.c.active.is_(True), matches).order_by(webhook_configs.c.id)
            after = None
            body = response.model_dump(mode="json")
            while True:
                page = matching.where(webhook_configs.c.id > after) if after is not None else matching
                hook_ids = list(await session.scalars(page.limit(100)))
                if not hook_ids:
                    break
                await session.execute(insert(deliveries), [
                    dict(id=str(uuid4()), hook_id=hook_id, observation_id=observation_id,
                         payload=body, attempts=0, due_at=now, state="pending") for hook_id in hook_ids])
                if len(hook_ids) < 100:
                    break
                after = hook_ids[-1]
        committed_response = response
    if drift_record is not None:
        from jm_hosted.drift import DriftDetector
        detector = request.app.state.drift_detectors.setdefault((tenant, space_id), DriftDetector())
        detector.update(*drift_record)
    assert committed_response is not None
    return committed_response
