"""Epoch geometry, CAS activation, and checkpoint binding primitives."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import json
from threading import RLock
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import entity_checkpoints, entity_epochs
from jm_hosted.scoring.expressions import ExpressionCompiler


class EpochError(ValueError):
    """Base class for invalid or stale epoch operations."""


class EpochCASConflict(EpochError):
    """Raised when activation's expected active epoch is stale."""


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def geometry_hash(*, categories: list[str], actions: list[str], factors: list[str],
                  expressions: Mapping[str, Any], prior: Any) -> str:
    """Return the stable hash of all immutable epoch geometry."""
    geometry = {"actions": actions, "categories": categories, "expressions": expressions,
                "factors": factors, "prior": prior}
    return hashlib.sha256(_json(geometry).encode("utf-8")).hexdigest()


def checkpoint_mac(state: Mapping[str, Any], *, tenant_id: str, space_id: str,
                   epoch: int, geometry: str, secret: bytes) -> str:
    """MAC a state snapshot together with the epoch geometry it belongs to."""
    payload = _json({"epoch": epoch, "geometry_hash": geometry, "state": state}).encode("utf-8")
    key = hmac.new(secret, f"jm-entity-epoch:{tenant_id}:{space_id}".encode(), hashlib.sha256).digest()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def verify_checkpoint(state: Mapping[str, Any], expected_mac: str, *, tenant_id: str,
                      space_id: str, epoch: int, geometry: str, secret: bytes) -> None:
    actual = checkpoint_mac(state, tenant_id=tenant_id, space_id=space_id, epoch=epoch,
                            geometry=geometry, secret=secret)
    if not hmac.compare_digest(actual, expected_mac):
        raise EpochError("epoch checkpoint integrity failure")


def _prior(values: Any) -> Any:
    if isinstance(values, list):
        result = []
        for value in values:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
                raise EpochError("epoch prior must contain finite unit values")
            result.append(float(value))
        return result
    if isinstance(values, Mapping):
        return {str(key): _prior(value) for key, value in values.items()}
    if isinstance(values, (int, float)) and not isinstance(values, bool) and 0 <= float(values) <= 1:
        return float(values)
    raise EpochError("epoch prior must contain finite unit values")


@dataclass(frozen=True)
class EpochDefinition:
    id: UUID
    tenant_id: str
    space_id: UUID
    epoch: int
    categories: tuple[str, ...]
    actions: tuple[str, ...]
    factors: tuple[str, ...]
    expressions: Mapping[str, Any]
    prior: Any
    geometry_hash: str
    state: str = "draft"
    parent_epoch: int | None = None


@dataclass
class RuntimeReset:
    """The complete runtime reset produced by activation."""

    epoch: int
    geometry_hash: str
    gate_counters: dict[str, int] = field(default_factory=dict)
    centroids: Any = None
    checkpoint: dict[str, Any] = field(default_factory=dict)


class EpochRegistry:
    """Small deterministic registry used by the in-memory API and unit tests."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._epochs: dict[tuple[str, UUID], list[EpochDefinition]] = {}
        self._runtime: dict[tuple[str, UUID], RuntimeReset] = {}

    def create(self, *, tenant_id: str, space_id: UUID, categories: list[str], actions: list[str],
               factors: list[str], expressions: Mapping[str, Any], prior: Any,
               parent_epoch: int | None = None) -> EpochDefinition:
        compiler = ExpressionCompiler(expressions)
        for expression in expressions.values():
            compiler.compile(expression)
        normalized_prior = _prior(prior)
        key = (tenant_id, space_id)
        with self._lock:
            current = self._epochs.get(key, [])
            number = max((item.epoch for item in current), default=-1) + 1
            definition = EpochDefinition(
                id=uuid4(), tenant_id=tenant_id, space_id=space_id, epoch=number,
                categories=tuple(categories), actions=tuple(actions), factors=tuple(factors),
                expressions=json.loads(_json(expressions)), prior=normalized_prior,
                geometry_hash=geometry_hash(categories=categories, actions=actions, factors=factors,
                                            expressions=expressions, prior=normalized_prior),
                parent_epoch=parent_epoch,
            )
            current.append(definition)
            self._epochs[key] = current
            return definition

    def active(self, tenant_id: str, space_id: UUID) -> EpochDefinition | None:
        with self._lock:
            return next((item for item in reversed(self._epochs.get((tenant_id, space_id), []))
                         if item.state == "active"), None)

    def activate(self, tenant_id: str, space_id: UUID, epoch: int, *,
                 expected_epoch: int | None, warm_start: Any = None) -> RuntimeReset:
        key = (tenant_id, space_id)
        with self._lock:
            definitions = self._epochs.get(key, [])
            active = next((item for item in reversed(definitions) if item.state == "active"), None)
            actual = active.epoch if active is not None else None
            if actual != expected_epoch:
                raise EpochCASConflict(f"expected epoch {expected_epoch}, found {actual}")
            target = next((item for item in definitions if item.epoch == epoch), None)
            if target is None or target.state not in {"draft", "active"}:
                raise EpochError("epoch is not activatable")
            if target.state == "active":
                existing = self._runtime.get(key)
                if existing is not None:
                    return existing
            for index, item in enumerate(definitions):
                if item.state == "active":
                    definitions[index] = EpochDefinition(**{**item.__dict__, "state": "retired"})
            definitions[definitions.index(target)] = EpochDefinition(**{**target.__dict__, "state": "active"})
            seed = target.prior if warm_start is None else _prior(warm_start)
            reset = RuntimeReset(epoch=target.epoch, geometry_hash=target.geometry_hash,
                                 gate_counters={}, centroids=seed,
                                 checkpoint={"epoch": target.epoch, "geometry_hash": target.geometry_hash})
            self._runtime[key] = reset
            return reset

    def runtime(self, tenant_id: str, space_id: UUID) -> RuntimeReset | None:
        with self._lock:
            return self._runtime.get((tenant_id, space_id))

    def may_train(self, *, receipt_epoch: int, active_epoch: int | None) -> bool:
        return active_epoch is not None and receipt_epoch == active_epoch


async def active_epoch(session: AsyncSession, space_id: str) -> Any:
    """Read the active epoch without applying a result-set limit first."""
    return (await session.execute(select(entity_epochs).where(
        entity_epochs.c.space_id == space_id, entity_epochs.c.state == "active").order_by(
            entity_epochs.c.epoch.desc()))).mappings().first()


async def activate_persisted_epoch(session: AsyncSession, *, tenant_id: str, space_id: str,
                                   epoch_id: str, expected_epoch: int | None,
                                   secret: bytes, warm_start: Any = None) -> Any:
    """CAS-activate an immutable row and write its geometry-bound checkpoint."""
    current = (await session.execute(select(entity_epochs).where(
        entity_epochs.c.space_id == space_id, entity_epochs.c.state == "active").order_by(
            entity_epochs.c.epoch.desc()).with_for_update())).mappings().first()
    actual = int(current["epoch"]) if current is not None else None
    if actual != expected_epoch:
        raise EpochCASConflict(f"expected epoch {expected_epoch}, found {actual}")
    target = (await session.execute(select(entity_epochs).where(
        entity_epochs.c.id == epoch_id, entity_epochs.c.tenant_id == tenant_id,
        entity_epochs.c.space_id == space_id).with_for_update())).mappings().first()
    if target is None or target["state"] not in {"draft", "active"}:
        raise EpochError("epoch is not activatable")
    now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    await session.execute(update(entity_epochs).where(
        entity_epochs.c.space_id == space_id, entity_epochs.c.state == "active").values(state="retired"))
    await session.execute(update(entity_epochs).where(entity_epochs.c.id == epoch_id).values(
        state="active", activated_at=now))
    seed = target["prior"] if warm_start is None else _prior(warm_start)
    state = {"centroids": seed, "gate_counters": {}, "epoch": int(target["epoch"])}
    mac = checkpoint_mac(state, tenant_id=tenant_id, space_id=space_id, epoch=int(target["epoch"]),
                         geometry=str(target["geometry_hash"]), secret=secret)
    await session.execute(insert(entity_checkpoints).values(
        id=str(uuid4()), tenant_id=tenant_id, space_id=space_id, epoch=int(target["epoch"]),
        geometry_hash=target["geometry_hash"], state=state, mac=mac))
    from jm_hosted.conservation.budget import refresh_space
    await refresh_space(session,tenant_id,space_id)
    return target


__all__ = ["EpochCASConflict", "EpochDefinition", "EpochError", "EpochRegistry", "RuntimeReset",
           "active_epoch", "activate_persisted_epoch", "checkpoint_mac", "geometry_hash", "verify_checkpoint"]
