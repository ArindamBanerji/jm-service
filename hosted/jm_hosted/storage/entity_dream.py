"""Durable Dream rules, scheduling and fenced item progress.

The worker keeps computation outside database transactions.  The database
only owns admission, leases, cursors and idempotent result commits.
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from jm_hosted.timing import parse_timestamp
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import Insert as PGInsert, insert as pg_insert
from sqlalchemy.dialects.sqlite import Insert as SQLiteInsert, insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import (
    entities, entity_dream_items, entity_dream_rules, entity_dream_runs,
    entity_dream_schedules, entity_dream_tenant_slots,
)

POLL_SECONDS = 15
LEASE_SECONDS = 45
RENEW_SECONDS = 15
PAGE_SIZE = 32
MAX_ATTEMPTS = 5
MAX_TENANTS_PER_POLL = 16
MAX_RUNS_PER_WORKER = 2


class DreamRuleError(ValueError):
    """A rule is not one of the bounded, typed Dream definitions."""


class DreamLeaseLost(RuntimeError):
    """A worker attempted to publish after its run/item lease was fenced."""


def _utc(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    try:
        parsed = parse_timestamp(value, assume_utc=True)
    except (TypeError, ValueError) as exc:
        raise DreamRuleError("source timestamp must be an ISO-8601 UTC value") from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def _compare_utc(value: datetime | str | None, fallback: datetime) -> datetime:
    """Normalize database timestamps before Python-side lease comparisons."""
    normalized = _utc(value)
    return normalized if normalized is not None else fallback


def _path(value: Mapping[str, Any], path: str) -> Any:
    current: Any = value
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def validate_rule(rule_type: str, definition: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize the two hosted Dream rule types."""
    if rule_type not in {"stale_field_decay", "recompute"}:
        raise DreamRuleError("rule_type must be stale_field_decay or recompute")
    if not isinstance(definition, Mapping):
        raise DreamRuleError("rule definition must be an object")
    value = dict(definition)
    if rule_type == "stale_field_decay":
        field = value.get("field")
        half_life = value.get("half_life_seconds")
        if not isinstance(field, str) or not field.startswith("state.") or len(field) > 256:
            raise DreamRuleError("stale_field_decay.field must be a state path")
        if isinstance(half_life, bool) or not isinstance(half_life, (int, float)):
            raise DreamRuleError("half_life_seconds must be numeric")
        if not math.isfinite(float(half_life)) or float(half_life) <= 0:
            raise DreamRuleError("half_life_seconds must be finite and positive")
        source = value.get("source_time", "updated_at")
        if source not in {"updated_at", "source_watermark"}:
            raise DreamRuleError("source_time must be updated_at or source_watermark")
        value["half_life_seconds"] = float(half_life)
        value["source_time"] = source
        return value
    fields = value.get("fields")
    if not isinstance(fields, Sequence) or isinstance(fields, (str, bytes)) or not fields:
        raise DreamRuleError("recompute.fields must be a non-empty list")
    if len(fields) > 64 or any(not isinstance(item, str) or not item.startswith("state.") for item in fields):
        raise DreamRuleError("recompute fields must be bounded state paths")
    if len(set(fields)) != len(fields):
        raise DreamRuleError("recompute fields must be unique")
    value["fields"] = list(fields)
    return value


def evaluate_rule(rule_type: str, definition: Mapping[str, Any], entity: Mapping[str, Any],
                  *, now: datetime, source_watermark: datetime | str | None = None) -> dict[str, Any]:
    """Evaluate a rule using source time, never processing time as provenance."""
    normalized = validate_rule(rule_type, definition)
    state = entity.get("state") if isinstance(entity.get("state"), Mapping) else entity
    if rule_type == "stale_field_decay":
        raw = _path({"state": state}, normalized["field"])
        source = source_watermark if normalized["source_time"] == "source_watermark" else entity.get("updated_at")
        source_at = _utc(source)
        age = max(0.0, (now.astimezone(timezone.utc) - source_at).total_seconds()) if source_at else 0.0
        numeric = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw)) else 0.0
        value = numeric * 2.0 ** (-age / normalized["half_life_seconds"])
        return {"field": normalized["field"], "value": float(max(0.0, min(1.0, value))),
                "source_time": source_at.isoformat() if source_at else None, "age_seconds": age}
    values = {field: _path({"state": state}, field) for field in normalized["fields"]}
    source_at = _utc(source_watermark)
    return {"fields": values, "source_time": source_at.isoformat() if source_at is not None else None}


def retry_delay(attempt: int, *, rng: random.Random | None = None) -> float:
    """Return full-jitter seconds for a transient attempt."""
    if attempt < 1:
        raise ValueError("attempt must be positive")
    maximum = min(60.0, 2.0 * (2 ** (attempt - 1)))
    return (rng or random).uniform(0.0, maximum)


async def create_rule(session: AsyncSession, *, tenant_id: str, space_id: str, name: str,
                      rule_type: str, definition: Mapping[str, Any], created_by: str = "owner") -> dict[str, Any]:
    normalized = validate_rule(rule_type, definition)
    latest = await session.scalar(select(entity_dream_rules.c.rule_version).where(
        entity_dream_rules.c.space_id == space_id, entity_dream_rules.c.name == name
    ).order_by(entity_dream_rules.c.rule_version.desc()).limit(1))
    row = {"id": str(uuid4()), "tenant_id": tenant_id, "space_id": space_id,
           "rule_version": int(latest or 0) + 1, "name": name, "rule_type": rule_type,
           "definition": normalized, "status": "active", "created_by": created_by}
    await session.execute(insert(entity_dream_rules).values(**row))
    return row


async def enqueue_run(session: AsyncSession, *, tenant_id: str, space_id: str, rule: Mapping[str, Any],
                      epoch: int, trigger: str, scheduled_for: datetime | None = None,
                      now: datetime | None = None) -> dict[str, Any]:
    if trigger not in {"manual", "scheduled", "catchup"}:
        raise ValueError("invalid Dream trigger")
    current = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    existing = (await session.execute(select(entity_dream_runs).where(
        entity_dream_runs.c.space_id == space_id, entity_dream_runs.c.epoch == epoch,
        entity_dream_runs.c.rule_version == int(rule["rule_version"]),
        entity_dream_runs.c.status.in_(("queued", "running"))).order_by(entity_dream_runs.c.created_at)
    )).mappings().first()
    if existing is not None:
        return dict(existing)
    row = {"id": str(uuid4()), "tenant_id": tenant_id, "space_id": space_id,
           "rule_id": str(rule["id"]), "rule_version": int(rule["rule_version"]), "epoch": epoch,
           "trigger": trigger, "scheduled_for": scheduled_for, "status": "queued",
           "next_due_at": current, "attempts": 0}
    await session.execute(insert(entity_dream_runs).values(**row))
    return row


async def claim_runs(session: AsyncSession, *, worker_id: str, now: datetime | None = None,
                     limit: int = MAX_RUNS_PER_WORKER) -> list[dict[str, Any]]:
    """Claim at most one ready run per tenant, in least-served order."""
    current = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    expired = (entity_dream_runs.c.status == "running") & (entity_dream_runs.c.lease_until <= current)
    ready = ((entity_dream_runs.c.status == "queued") | expired) & (entity_dream_runs.c.next_due_at <= current)
    runs, slots = entity_dream_runs, entity_dream_tenant_slots
    # Rank tenants before limiting candidates so one backlog cannot occupy every slot.
    candidates = select(runs.c.id, slots.c.last_served_at, func.row_number().over(
        partition_by=runs.c.tenant_id, order_by=(runs.c.next_due_at, runs.c.id)).label("position")
    ).select_from(runs.outerjoin(slots, slots.c.tenant_id == runs.c.tenant_id)).where(
        ready, slots.c.lease_until.is_(None) | (slots.c.lease_until <= current)).subquery()
    rows = list((await session.execute(select(runs).join(candidates, candidates.c.id == runs.c.id)
        .where(candidates.c.position == 1).order_by(candidates.c.last_served_at.nullsfirst(),
            runs.c.next_due_at, runs.c.tenant_id, runs.c.id).limit(MAX_TENANTS_PER_POLL)
        .with_for_update(skip_locked=True, of=runs))).mappings())
    claimed: list[dict[str, Any]] = []
    tenants: set[str] = set()
    for candidate in rows:
        tenant = str(candidate["tenant_id"])
        if tenant in tenants or len(claimed) >= limit:
            continue
        token = str(uuid4())
        lease = current + timedelta(seconds=LEASE_SECONDS)
        acquire: PGInsert | SQLiteInsert = pg_insert(slots) if session.get_bind().dialect.name == "postgresql" else sqlite_insert(slots)
        values = dict(lease_until=lease, lease_token=token, worker_id=worker_id,
                      last_served_at=current, updated_at=current)
        if await session.scalar(acquire.values(tenant_id=tenant, **values).on_conflict_do_update(
            index_elements=[slots.c.tenant_id], set_=values,
            where=slots.c.lease_until.is_(None) | (slots.c.lease_until <= current)
        ).returning(slots.c.tenant_id)) is None:
            continue
        changed = (await session.execute(update(entity_dream_runs).where(
            entity_dream_runs.c.id == candidate["id"], ready).values(
                status="running", lease_until=lease, lease_token=token, worker_id=worker_id,
                attempts=entity_dream_runs.c.attempts + 1, updated_at=current).returning(entity_dream_runs))).mappings().first()
        if changed is not None:
            claimed.append(dict(changed)); tenants.add(tenant)
    return claimed


async def page_entities(session: AsyncSession, run: Mapping[str, Any], *, limit: int = PAGE_SIZE) -> list[dict[str, Any]]:
    query = select(entities).where(entities.c.tenant_id == run["tenant_id"], entities.c.space_id == run["space_id"])
    if run.get("cursor_entity_id") is not None:
        query = query.where(entities.c.id > str(run["cursor_entity_id"]))
    rows = (await session.execute(query.order_by(entities.c.id).limit(min(PAGE_SIZE, limit)))).mappings()
    return [dict(row) for row in rows]


async def claim_item(session: AsyncSession, *, run: Mapping[str, Any], entity_id: str,
                     source_revision: int | None, source_watermark: datetime | None,
                     now: datetime | None = None) -> dict[str, Any]:
    current = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    existing = (await session.execute(select(entity_dream_items).where(
        entity_dream_items.c.run_id == run["id"], entity_dream_items.c.entity_id == entity_id,
        entity_dream_items.c.rule_version == run["rule_version"]))).mappings().first()
    if existing is not None and existing["state"] == "completed":
        return dict(existing)
    values = {"tenant_id": run["tenant_id"], "space_id": run["space_id"], "run_id": run["id"],
              "entity_id": entity_id, "rule_version": run["rule_version"], "state": "running",
              "attempts": int(existing["attempts"] if existing else 0) + 1,
              "lease_until": current + timedelta(seconds=LEASE_SECONDS), "lease_token": run["lease_token"],
              "source_revision": source_revision, "source_watermark": source_watermark, "updated_at": current}
    if existing is None:
        values["id"] = str(uuid4())
        await session.execute(insert(entity_dream_items).values(**values))
    else:
        await session.execute(update(entity_dream_items).where(entity_dream_items.c.id == existing["id"]).values(**values))
    row = (await session.execute(select(entity_dream_items).where(
        entity_dream_items.c.run_id == run["id"], entity_dream_items.c.entity_id == entity_id))).mappings().one()
    return dict(row)


async def commit_item(session: AsyncSession, *, run_id: str, item_id: str, lease_token: str,
                      entity_id: str, result: Mapping[str, Any] | None, state: str = "completed",
                      next_cursor: str | None = None, done: bool = False,
                      now: datetime | None = None) -> None:
    current = now or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    item = (await session.execute(update(entity_dream_items).where(
        entity_dream_items.c.id == item_id, entity_dream_items.c.run_id == run_id,
        entity_dream_items.c.state == "running", entity_dream_items.c.lease_token == lease_token,
        entity_dream_items.c.lease_until > current).values(
            state=state, result=result, lease_until=None, lease_token=None, updated_at=current
        ).returning(entity_dream_items.c.id))).scalar_one_or_none()
    if item is None:
        raise DreamLeaseLost("Dream item lease was lost before commit")
    values: dict[str, Any] = {"cursor_entity_id": next_cursor, "updated_at": current}
    if done:
        values.update(status="completed", lease_until=None, lease_token=None, completed_at=current)
    changed = (await session.execute(update(entity_dream_runs).where(
        entity_dream_runs.c.id == run_id, entity_dream_runs.c.status == "running",
        entity_dream_runs.c.lease_token == lease_token, entity_dream_runs.c.lease_until > current
    ).values(**values).returning(entity_dream_runs.c.id))).scalar_one_or_none()
    if changed is None:
        raise DreamLeaseLost("Dream run lease was lost before cursor commit")


async def cancel_entity(session: AsyncSession, *, tenant_id: str, entity_id: str) -> int:
    result = await session.execute(update(entity_dream_items).where(
        entity_dream_items.c.tenant_id == tenant_id, entity_dream_items.c.entity_id == entity_id,
        entity_dream_items.c.state.in_(("queued", "running"))).values(state="cancelled", lease_until=None, lease_token=None))
    await session.execute(update(entity_dream_runs).where(
        entity_dream_runs.c.tenant_id == tenant_id, entity_dream_runs.c.space_id.in_(
            select(entity_dream_items.c.space_id).where(entity_dream_items.c.entity_id == entity_id)),
        entity_dream_runs.c.status.in_(("queued", "running"))).values(status="cancelled", lease_until=None, lease_token=None))
    return int(getattr(result, "rowcount", 0) or 0)


async def cancel_tenant(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(update(entity_dream_items).where(entity_dream_items.c.tenant_id == tenant_id,
                                   entity_dream_items.c.state.in_(("queued", "running"))).values(state="cancelled"))
    await session.execute(update(entity_dream_runs).where(entity_dream_runs.c.tenant_id == tenant_id,
                                   entity_dream_runs.c.status.in_(("queued", "running"))).values(status="cancelled"))


__all__ = [
    "DreamLeaseLost", "DreamRuleError", "LEASE_SECONDS", "MAX_ATTEMPTS", "PAGE_SIZE", "POLL_SECONDS",
    "RENEW_SECONDS", "claim_item", "claim_runs", "commit_item", "create_rule", "enqueue_run",
    "evaluate_rule", "page_entities", "retry_delay", "validate_rule", "cancel_entity", "cancel_tenant",
]
