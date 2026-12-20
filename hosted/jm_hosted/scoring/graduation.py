"""Append-only observation of category autonomy-level transitions."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Literal, Mapping
from uuid import UUID, uuid4

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import graduation_ledger
from jm_hosted.models import Gate
from jm_hosted.scoring.gate import autonomy, wilson_lower

Level = Literal["SHADOW", "PROPOSE", "ACT"]
Trigger = Literal[
    "threshold_met", "regime_shift", "admin_override", "requalification_passed", "evidence_insufficient", "transfer_applied",
]


@dataclass(frozen=True)
class GraduationRecord:
    id: UUID
    tenant_id: str
    space_id: UUID
    category_id: str
    previous_level: Level
    new_level: Level
    timestamp: datetime
    evidence_snapshot: Mapping[str, Any]
    trigger: Trigger
    receipt_id: UUID | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id), "tenant_id": self.tenant_id, "space_id": str(self.space_id),
            "category_id": self.category_id, "previous_level": self.previous_level,
            "new_level": self.new_level, "timestamp": self.timestamp.isoformat(),
            "evidence_snapshot": dict(self.evidence_snapshot), "trigger": self.trigger,
            "receipt_id": str(self.receipt_id) if self.receipt_id else None,
        }


@dataclass
class GraduationLedger:
    """An in-memory append-only ledger used by fixtures and local replay."""

    _records: list[GraduationRecord] = field(default_factory=list)

    @property
    def records(self) -> tuple[GraduationRecord, ...]:
        return tuple(self._copy_record(record) for record in self._records)

    @staticmethod
    def _copy_record(record: GraduationRecord) -> GraduationRecord:
        return replace(record, evidence_snapshot=MappingProxyType(deepcopy(dict(record.evidence_snapshot))))

    def current_level(self, category_id: str) -> Level:
        for record in reversed(self._records):
            if record.category_id == category_id:
                return record.new_level
        return "SHADOW"

    @staticmethod
    def snapshot(gate: Gate, confirmed: int) -> dict[str, Any]:
        accuracy = gate.q if gate.q is not None else 0.0
        return {
            "verified_count": int(gate.verified), "correct_count": int(confirmed),
            "accuracy": round(float(accuracy), 6),
            "wilson_lower_bound": round(wilson_lower(int(confirmed), int(gate.verified)), 6),
            "conservation_check": gate.status, "theta_min": gate.theta,
        }

    def record_transition(
        self, tenant_id: str, space_id: UUID, category_id: str, previous_level: Level,
        new_level: Level, evidence_snapshot: Mapping[str, Any], trigger: Trigger,
        receipt_id: UUID | None = None, timestamp: datetime | None = None,
    ) -> GraduationRecord:
        if previous_level == new_level and trigger != "transfer_applied":
            raise ValueError("graduation ledger only records level changes")
        if self.current_level(category_id) != previous_level:
            raise ValueError("previous level does not match the append-only ledger")
        record = GraduationRecord(
            id=uuid4(), tenant_id=tenant_id, space_id=space_id, category_id=category_id,
            previous_level=previous_level, new_level=new_level,
            timestamp=(timestamp or datetime.now(timezone.utc)).astimezone(timezone.utc),  # TIMING-SAFE: server-owned UTC timestamp
            evidence_snapshot=MappingProxyType(deepcopy(dict(evidence_snapshot))), trigger=trigger, receipt_id=receipt_id,
        )
        self._records.append(record)
        return self._copy_record(record)

    def observe(
        self, tenant_id: str, space_id: UUID, category_id: str, gate: Gate, confirmed: int,
        *, admin_act_enabled: bool = False, receipt_id: UUID | None = None,
        trigger: Trigger | None = None, forced_shadow: bool = False,
    ) -> GraduationRecord | None:
        previous = self.current_level(category_id)
        new_level: Level = "SHADOW" if forced_shadow else autonomy(gate, confirmed, admin_act_enabled)
        if previous == new_level:
            return None
        selected_trigger: Trigger = trigger or (
            "threshold_met" if ("SHADOW", "PROPOSE", "ACT").index(new_level) >
            ("SHADOW", "PROPOSE", "ACT").index(previous) else "evidence_insufficient"
        )
        snapshot = self.snapshot(gate, confirmed)
        if forced_shadow:
            snapshot["conservation_check"] = "CLOSED"
        return self.record_transition(
            tenant_id, space_id, category_id, previous, new_level,
            snapshot, selected_trigger, receipt_id,
        )

    def summary(self, category_id: str, now: datetime | None = None,
                decisions_since_transition: int = 0) -> dict[str, Any]:
        current = self.current_level(category_id)
        latest = next((record for record in reversed(self._records) if record.category_id == category_id), None)
        moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        days = (moment - latest.timestamp).total_seconds() / 86400 if latest else 0.0
        thresholds: dict[str, dict[str, Any] | None] = {
            "SHADOW": {"verified_count": 20, "wilson_lower_bound": 0.70},
            "PROPOSE": {"verified_count": 80, "wilson_lower_bound": 0.90},
            "ACT": None,
        }
        return {
            "category_id": category_id, "current_level": current,
            "days_at_level": round(max(0.0, days), 3),
            "decisions_since_last_transition": max(0, int(decisions_since_transition)),
            "next_threshold": thresholds[current],
        }


async def record_gate_transition(
    request: Any, tenant_id: str, space_id: UUID, category_id: str, gate: Gate,
    confirmed: int, *, admin_act_enabled: bool = False, receipt_id: UUID | None = None,
    trigger: Trigger | None = None, forced_shadow: bool = False,
) -> dict[str, Any] | None:
    """Record a changed autonomy level in the appropriate application store."""
    if request.app.state.store is None:
        ledgers: dict[tuple[str, UUID], GraduationLedger] = request.app.state.graduation_ledgers
        ledger = ledgers.setdefault((tenant_id, space_id), GraduationLedger())
        record = ledger.observe(tenant_id, space_id, category_id, gate, confirmed,
                                admin_act_enabled=admin_act_enabled, receipt_id=receipt_id,
                                trigger=trigger, forced_shadow=forced_shadow)
        return record.as_dict() if record is not None else None

    async with request.app.state.store.space_write(tenant_id, exclusive=True) as session:
        return await append_db_transition(session, tenant_id, space_id, category_id, gate, confirmed,
                                          admin_act_enabled, receipt_id, trigger, forced_shadow)


async def append_db_transition(
    session: AsyncSession, tenant_id: str, space_id: UUID, category_id: str, gate: Gate,
    confirmed: int, admin_act_enabled: bool, receipt_id: UUID | None, trigger: Trigger | None, forced_shadow: bool,
) -> dict[str, Any] | None:
    """Append using the same space write transaction that produced the gate."""
    latest = (await session.execute(select(graduation_ledger.c.new_level).where(
        graduation_ledger.c.tenant_id == tenant_id, graduation_ledger.c.space_id == str(space_id),
        graduation_ledger.c.category_id == category_id).order_by(
            graduation_ledger.c.timestamp.desc(), graduation_ledger.c.id.desc()).limit(1))).scalar()
    previous: Level = latest if latest in {"SHADOW", "PROPOSE", "ACT"} else "SHADOW"
    new_level: Level = "SHADOW" if forced_shadow else autonomy(gate, confirmed, admin_act_enabled)
    if previous == new_level:
        return None
    selected_trigger: Trigger = trigger or (
        "threshold_met" if ("SHADOW", "PROPOSE", "ACT").index(new_level) >
        ("SHADOW", "PROPOSE", "ACT").index(previous) else "evidence_insufficient"
    )
    timestamp = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
    snapshot = GraduationLedger.snapshot(gate, confirmed)
    if forced_shadow:
        snapshot["conservation_check"] = "CLOSED"
    identifier = uuid4()
    await session.execute(insert(graduation_ledger).values(
        id=str(identifier), tenant_id=tenant_id, space_id=str(space_id), category_id=category_id,
        previous_level=previous, new_level=new_level, timestamp=timestamp,
        evidence_json=snapshot, trigger=selected_trigger,
        receipt_id=str(receipt_id) if receipt_id else None))
    return {
        "id": str(identifier), "tenant_id": tenant_id, "space_id": str(space_id),
        "category_id": category_id, "previous_level": previous, "new_level": new_level,
        "timestamp": timestamp.isoformat(), "evidence_snapshot": snapshot,
        "trigger": selected_trigger, "receipt_id": str(receipt_id) if receipt_id else None,
    }


__all__ = ["GraduationLedger", "GraduationRecord", "Level", "Trigger", "record_gate_transition"]
