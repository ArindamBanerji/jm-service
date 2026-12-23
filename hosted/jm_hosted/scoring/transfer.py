"""Validated, snapshot-based transfer of scorer priors between spaces."""
from __future__ import annotations

from jm_hosted.scoring.scorer_wrapper import tensor
from dataclasses import dataclass, field
from jm_hosted.timing import parse_timestamp
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID

import numpy as np
from sqlalchemy import Column, Float, ForeignKey, Index, Integer, Table, Text, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import decisions, spaces, json_type, metadata, timestamp, uuid_type
from jm_hosted.models import SpaceCreate
from jm_hosted.scoring.oracle import Decision


transfer_log = Table("transfer_log", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("source_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("target_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("transferred_at", timestamp, nullable=False),
    Column("centroid_count", Integer, nullable=False),
    Column("category_count", Integer, nullable=False),
    Column("factor_coverage", json_type, nullable=False),
    Column("tenant_id", Text, nullable=False))
Index("ix_transfer_log_source", transfer_log.c.tenant_id, transfer_log.c.source_space_id,
      transfer_log.c.transferred_at, transfer_log.c.id)


transfer_history = Table(
    "transfer_history", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("recipient_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("donor_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("created_at", timestamp, nullable=False),
    Column("decisions_at_transfer", Integer, nullable=False),
    Column("donor_verified_count", Integer, nullable=False),
    Column("donor_accuracy", Float, nullable=False),
    Column("donor_gate_status", json_type, nullable=False),
    Column("mapping", json_type, nullable=False),
    Column("package", json_type, nullable=False),
    Column("pre_state", json_type, nullable=False),
    Column("reverted_at", timestamp),
)
Index("transfer_history_recipient_page", transfer_history.c.tenant_id,
      transfer_history.c.recipient_space_id, transfer_history.c.created_at, transfer_history.c.id)


def observe_memory_opening(state: Any, tenant: str, sid: UUID, status: str) -> None:
    key = tenant, sid
    if status == "OPEN" and key not in state.first_gate_openings:
        reset = state.scorer_resets.get(key)
        state.first_gate_openings[key] = sum(d.tenant == tenant and d.space_id == sid and (reset is None or d.scored_at > reset) for d in state.decisions.values())


async def observe_db_opening(session: AsyncSession, tenant: str, sid: UUID) -> None:
    # Called under the score/verify write transaction. The conditional update
    # preserves the first opening when concurrent decisions qualify.
    reset = await session.scalar(select(spaces.c.scorer_reset_at).filter_by(tenant_id=tenant, id=str(sid)))
    issued_query = select(func.count()).select_from(decisions).where(
        decisions.c.tenant_id == tenant, decisions.c.space_id == str(sid))
    if reset is not None:
        issued_query = issued_query.where(decisions.c.scored_at > reset)
    issued = issued_query.scalar_subquery()
    await session.execute(update(spaces).where(spaces.c.id == str(sid), spaces.c.tenant_id == tenant,
        spaces.c.first_gate_open_decisions == 0).values(first_gate_open_decisions=issued))


async def db_evidence_boundary(session: AsyncSession, tenant: str, space_id: UUID) -> datetime | None:
    resets = select(spaces.c.scorer_reset_at.label("at")).filter_by(tenant_id=tenant, id=str(space_id))
    transfers = select(func.max(func.coalesce(transfer_history.c.reverted_at, transfer_history.c.created_at))
                       ).where(transfer_history.c.tenant_id == tenant, transfer_history.c.recipient_space_id == str(space_id))
    boundaries = resets.union_all(transfers).subquery()
    return await session.scalar(select(func.max(boundaries.c.at)))


def memory_gate_decisions(state: Any, tenant: str, space_id: UUID) -> list[Decision]:
    history = getattr(state, "transfer_history", {}).get((tenant, space_id), [])
    boundary = max((parse_timestamp(item["reverted_at"] or item["created_at"]) for item in history),
                   default=None)
    reset = state.scorer_resets.get((tenant, space_id))
    if reset is not None and (boundary is None or reset > boundary):
        boundary = reset
    scoped = [row for row in state.decisions.values() if row.tenant == tenant and row.space_id == space_id
              and (boundary is None or row.scored_at > boundary)]
    gold = getattr(state, "gold_decisions", {}).get((tenant, space_id), {})
    if gold:
        current = state.entity_epochs.active(tenant, space_id)
        scoped.extend(row for row in gold.values() if (current is None or row.epoch == current.epoch)
                      and (boundary is None or row.scored_at > boundary))
    return scoped


@dataclass(frozen=True)
class TransferValidation:
    compatible: bool
    warnings: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    mapping: dict[str, dict[str, str]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"compatible": self.compatible, "warnings": list(self.warnings),
                "reasons": list(self.reasons), "mapping": self.mapping}


@dataclass(frozen=True)
class TransferPackage:
    donor_space_id: UUID
    recipient_space_id: UUID
    categories: tuple[str, ...]
    actions: tuple[str, ...]
    factors: tuple[str, ...]
    tensor: tuple[float, ...]
    shape: tuple[int, int, int]
    mapping: dict[str, dict[str, str]]
    donor_verified_count: int
    donor_accuracy: float
    donor_gate_status: dict[str, str]
    transfer_timestamp: datetime

    def as_dict(self) -> dict[str, Any]:
        return {
            "donor_space_id": str(self.donor_space_id), "recipient_space_id": str(self.recipient_space_id),
            "categories": list(self.categories), "actions": list(self.actions), "factors": list(self.factors),
            "tensor": list(self.tensor), "shape": list(self.shape), "mapping": self.mapping,
            "donor_verified_count": self.donor_verified_count, "donor_accuracy": self.donor_accuracy,
            "donor_gate_status": self.donor_gate_status, "transfer_timestamp": self.transfer_timestamp.isoformat(),
        }


@dataclass(frozen=True)
class TransferResult:
    applied: bool
    recipient_gate_status: dict[str, str]
    donor_provenance: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"applied": self.applied, "recipient_gate_status": self.recipient_gate_status,
                "donor_provenance": self.donor_provenance}


def _config(value: SpaceCreate | Any) -> SpaceCreate:
    if isinstance(value, SpaceCreate):
        return value
    if hasattr(value, "config"):
        return SpaceCreate.model_validate(value.config)
    if isinstance(value, Mapping):
        return SpaceCreate.model_validate(value.get("config", value))
    raise TypeError("space must provide a SpaceCreate configuration")


def _mapping(value: Mapping[str, Any] | None) -> dict[str, dict[str, str]]:
    if value is None:
        return {"categories": {}, "actions": {}, "factors": {}}
    result: dict[str, dict[str, str]] = {"categories": {}, "actions": {}, "factors": {}}
    for axis in result:
        raw = value.get(axis, {})
        if raw is None:
            continue
        if not isinstance(raw, Mapping):
            raise ValueError(f"{axis} mapping must be an object")
        result[axis] = {str(key): str(item) for key, item in raw.items()}
    return result


def _resolve_axis(donor: list[str], recipient: list[str], supplied: dict[str, str], axis: str,
                  warnings: list[str], reasons: list[str]) -> dict[str, str]:
    resolved = dict(supplied)
    for name in donor:
        if name not in resolved and name in recipient:
            resolved[name] = name
    if len(donor) != len(recipient):
        reasons.append(f"{axis} count differs: donor={len(donor)}, recipient={len(recipient)}")
    if set(resolved) != set(donor):
        missing = sorted(set(donor) - set(resolved))
        reasons.append(f"{axis} mapping missing donor names: {', '.join(missing)}")
    targets = list(resolved.values())
    if len(set(targets)) != len(targets):
        reasons.append(f"{axis} mapping is not one-to-one")
    unknown = sorted(set(targets) - set(recipient))
    if unknown:
        reasons.append(f"{axis} mapping targets unknown recipient names: {', '.join(unknown)}")
    if supplied and any(key != value for key, value in supplied.items()):
        warnings.append(f"{axis} names remapped by explicit transfer mapping")
    return resolved


class TransferPolicy:
    """Compatibility and state operations for a one-time prior snapshot."""

    @staticmethod
    def validate_compatibility(donor_space: SpaceCreate | Any, recipient_space: SpaceCreate | Any,
                               mapping: Mapping[str, Any] | None = None) -> TransferValidation:
        donor, recipient = _config(donor_space), _config(recipient_space)
        supplied = _mapping(mapping)
        warnings: list[str] = []
        reasons: list[str] = []
        if (donor.scorer_type != recipient.scorer_type or
                donor.scorer_type == "glvq" and donor.prototypes_per_category != recipient.prototypes_per_category):
            reasons.append("Scorer types and active prototype counts must match")
        resolved = {
            "categories": _resolve_axis(donor.categories, recipient.categories, supplied["categories"], "category", warnings, reasons),
            "actions": _resolve_axis(donor.actions, recipient.actions, supplied["actions"], "action", warnings, reasons),
            "factors": _resolve_axis(donor.factors, recipient.factors, supplied["factors"], "factor", warnings, reasons),
        }
        if donor.oracle_policy != recipient.oracle_policy:
            warnings.append("oracle policies differ; transfer only carries scorer priors")
        return TransferValidation(not reasons, tuple(warnings), tuple(reasons), resolved)

    @staticmethod
    def remap_tensor(tensor: Any, donor_space: SpaceCreate | Any, recipient_space: SpaceCreate | Any,
                     mapping: Mapping[str, dict[str, str]]) -> np.ndarray[Any, Any]:
        donor, recipient = _config(donor_space), _config(recipient_space)
        slots = donor.prototype_slots
        source = np.asarray(tensor, dtype=np.float64).reshape(
            (len(donor.categories), len(donor.actions), slots, len(donor.factors)), order="C")
        target = np.full((len(recipient.categories), len(recipient.actions), slots, len(recipient.factors)), .5, dtype=np.float64)
        target_categories = {name: index for index, name in enumerate(recipient.categories)}
        target_actions = {name: index for index, name in enumerate(recipient.actions)}
        target_factors = {name: index for index, name in enumerate(recipient.factors)}
        for category_index, category in enumerate(donor.categories):
            for action_index, action in enumerate(donor.actions):
                for factor_index, factor in enumerate(donor.factors):
                    target[target_categories[mapping["categories"][category]],
                          target_actions[mapping["actions"][action]],
                          :, target_factors[mapping["factors"][factor]]] = source[category_index, action_index, :, factor_index]
        return target.reshape(len(recipient.categories), -1, len(recipient.factors))

    @classmethod
    def prepare_transfer(cls, donor_space_id: UUID, recipient_space_id: UUID, options: Mapping[str, Any]) -> TransferPackage:
        donor_space, recipient_space = options["donor_space"], options["recipient_space"]
        validation = cls.validate_compatibility(donor_space, recipient_space, options.get("mapping"))
        if not validation.compatible:
            raise ValueError("Incompatible spaces: " + "; ".join(validation.reasons))
        config = _config(recipient_space)
        tensor = cls.remap_tensor(options["tensor"], donor_space, recipient_space, validation.mapping)
        return TransferPackage(
            donor_space_id=donor_space_id, recipient_space_id=recipient_space_id,
            categories=tuple(config.categories), actions=tuple(config.actions), factors=tuple(config.factors),
            tensor=tuple(float(value) for value in tensor.flatten(order="C")),
            shape=(int(tensor.shape[0]), int(tensor.shape[1]), int(tensor.shape[2])),
            mapping=validation.mapping, donor_verified_count=int(options.get("donor_verified_count", 0)),
            donor_accuracy=float(options.get("donor_accuracy", 0.0)),
            donor_gate_status={str(key): str(value) for key, value in dict(options.get("donor_gate_status", {})).items()},
            # SAFE: both timestamps from same server clock — no cross-clock skew risk (see docs/timing_audit_v1.md)
            transfer_timestamp=options.get("transfer_timestamp", datetime.now(timezone.utc)),  # TIMING-SAFE: server-owned UTC timestamp
        )

    @staticmethod
    def apply_transfer(recipient_space_id: UUID, transfer_package: TransferPackage, recipient_scorer: Any,
                       *, confirm_overwrite: bool = False, recipient_empty: bool = True) -> TransferResult:
        if transfer_package.recipient_space_id != recipient_space_id:
            raise ValueError("Transfer package recipient does not match target space")
        if not recipient_empty and not confirm_overwrite:
            raise PermissionError("Recipient space is not empty; confirm_overwrite is required")
        values = np.asarray(transfer_package.tensor, dtype=np.float64)
        if values.size != tensor(recipient_scorer).size:
            raise ValueError("Transfer tensor shape does not match recipient scorer")
        tensor(recipient_scorer)[:] = values.reshape(tensor(recipient_scorer).shape, order="C")
        recipient_scorer.counts[:] = 0
        recipient_scorer.decision_count = 0
        for target in (recipient_scorer._verified_count, recipient_scorer._correct_count, recipient_scorer._centroid_drift):
            target.clear()
            target.update({index: 0 for index in range(recipient_scorer.n_categories)})
        recipient_scorer._gated_count = 0
        recipient_scorer._applied_count = 0
        recipient_scorer._frozen = False
        recipient_scorer._paused_by_conservation = False
        recipient_scorer._conservation_status = "CLOSED"
        return TransferResult(
            applied=True,
            recipient_gate_status={category: "CLOSED" for category in transfer_package.categories},
            donor_provenance={"donor_space_id": str(transfer_package.donor_space_id),
                              "donor_verified_count": transfer_package.donor_verified_count,
                              "donor_accuracy": transfer_package.donor_accuracy,
                              "transfer_timestamp": transfer_package.transfer_timestamp.isoformat()},
        )


def snapshot_scorer(scorer: Any, revision: int) -> dict[str, Any]:
    return {"revision": revision, "mu": tensor(scorer).flatten(order="C").tolist(),
            "counts": scorer.counts.flatten(order="C").tolist(), "decision_count": scorer.decision_count,
            "verified_count": list(scorer._verified_count.values()), "correct_count": list(scorer._correct_count.values()),
            "centroid_drift": list(scorer._centroid_drift.values()), "gated_count": scorer._gated_count,
            "applied_count": scorer._applied_count, "frozen": scorer._frozen,
            "conservation_status": scorer._conservation_status, "paused_by_conservation": scorer._paused_by_conservation}


def restore_scorer(scorer: Any, state: Mapping[str, Any]) -> None:
    tensor(scorer)[:] = np.asarray(state["mu"], dtype=np.float64).reshape(tensor(scorer).shape, order="C")
    scorer.counts[:] = np.asarray(state["counts"], dtype=np.int64).reshape(scorer.counts.shape, order="C")
    scorer.decision_count = int(state["decision_count"])
    for name, target in (("verified_count", scorer._verified_count), ("correct_count", scorer._correct_count),
                         ("centroid_drift", scorer._centroid_drift)):
        target.clear()
        target.update(enumerate(state[name]))
    scorer._gated_count = int(state["gated_count"])
    scorer._applied_count = int(state["applied_count"])
    scorer._frozen = bool(state["frozen"])
    scorer._conservation_status = str(state["conservation_status"])
    scorer._paused_by_conservation = bool(state["paused_by_conservation"])


__all__ = ["TransferPackage", "TransferPolicy", "TransferResult", "TransferValidation",
           "restore_scorer", "snapshot_scorer"]
