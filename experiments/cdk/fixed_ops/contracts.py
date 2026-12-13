"""Versioned, synthetic Fixed Operations records. Axes are positional on the wire."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal, Self, TypeAlias, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, model_validator

Timestamp = Annotated[datetime, AwareDatetime]
VERSION: Literal["fixed-ops/1"] = "fixed-ops/1"
SCORER_TARGET = "0.9.2"
POLICY = "reviewed-replay/1"
Category = Literal["maintenance", "repair", "recall", "warranty", "diagnostic", "tire_service"]
Kind = Literal["attendance", "acceptance"]
ArmAssignment = Literal["scored", "holdout", "panel"]
Scenario = Literal["CDK-06", "CDK-08", "CDK-09", "CDK-10", "CDK-11"]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Vector = Annotated[tuple[Unit, ...], Field(min_length=6, max_length=6)]
CATEGORIES: tuple[Category, ...] = get_args(Category)
ACTIONS = MappingProxyType(
    {
        "attendance": ("leave_alone", "extra_confirm", "offer_better_slot", "hold_backfill", "flag_advisor"),
        "acceptance": (
            "present_first",
            "present_with_context",
            "stage_parts_now",
            "hold_parts_until_confirmed",
        ),
    }
)
FACTORS = MappingProxyType(
    {
        "attendance": (
            "prior_show_rate",
            "confirmation_status",
            "days_since_last_visit",
            "appointment_lead_time",
            "time_slot_risk",
            "service_value",
        ),
        "acceptance": (
            "prior_approval_rate",
            "came_in_for_match",
            "estimate_vs_history",
            "days_since_last_decline",
            "service_urgency",
            "customer_tenure",
        ),
    }
)
PREFIX = "/cdk/live/fixed-ops"
ROUTES = {
    "POST": ("/session", "/score", "/verify"),
    "GET": ("/gates", "/factor-ranking", "/ledger", "/snapshot"),
    "WS": ("/events",),
}


def canonical(value: Any) -> bytes:
    return (
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Rooftop(Record):
    store: str
    group: str
    name: str
    brand: str
    profile: str
    timezone: str
    weekly: int = Field(gt=0)
    no_show: Unit
    category_weights: tuple[int, ...]
    lead_weights: tuple[int, ...]
    approved_sources: tuple[str, ...] = ()


class Visit(Record):
    at: Timestamp
    category: Category
    showed: bool
    amount_cents: int = Field(ge=0)
    approved: bool | None = None


class Customer(Record):
    id: str
    store: str
    visits: tuple[Visit, ...]


class Confirmation(Record):
    at: Timestamp
    status: Literal["confirmed", "pending", "declined"]


class Case(Record):
    id: str
    cohort: str
    store: str
    customer: str
    category: Category
    issued_at: Timestamp
    assignment: ArmAssignment
    factors: Vector
    missing: tuple[str, ...]
    policy: Literal["reviewed-replay/1"] = "reviewed-replay/1"

    @model_validator(mode="after")
    def check_missing(self) -> Self:
        names = FACTORS["attendance" if isinstance(self, Appointment) else "acceptance"]
        if len(set(self.missing)) != len(self.missing) or set(self.missing) - set(names):
            raise ValueError("Unknown or duplicate missing factor")
        if any(self.factors[names.index(k)] != 0.5 for k in self.missing):
            raise ValueError("Missing factors use the neutral value")
        return self


class Appointment(Case):
    booked_at: Timestamp
    scheduled_at: Timestamp
    no_show_cutoff: Timestamp
    service_date: date
    original_slot: str
    executed_slot: str | None = None
    estimate_cents: int = Field(ge=0)
    confirmations: tuple[Confirmation, ...]

    @model_validator(mode="after")
    def check_schedule(self) -> Self:
        if not self.booked_at <= self.issued_at <= self.scheduled_at <= self.no_show_cutoff:
            raise ValueError("Appointment precedes booking")
        return self


class ServiceFlag(Case):
    appointment: str
    line: str
    component: str
    safety: bool
    estimate_cents: int = Field(ge=0)
    urgency: Unit


DecisionCase: TypeAlias = Appointment | ServiceFlag


class Intervention(Record):
    """Observed workflow facts for the D02/D03 action-specific adjudicators."""

    standard_cadence_at: Timestamp | None = None
    extra_contact_at: Timestamp | None = None
    acknowledged_at: Timestamp | None = None
    accepted_slot: Timestamp | None = None
    rescheduled_ro: str | None = None
    backfill_ro: str | None = None
    advisor_intervention_at: Timestamp | None = None
    advisor_recovery_ro: str | None = None
    staged_at: Timestamp | None = None
    held_until: Timestamp | None = None
    part_used: bool | None = None
    presented_at: Timestamp | None = None
    presentation_order: int | None = None
    context_shown: bool | None = None
    preparation_objective: str | None = None
    objective_met: bool | None = None


class ROLine(Record):
    """Business outcome, including ordinary booked work with no preparation receipt."""

    ro: str
    line: str
    appointment: str
    component: str
    flag: str | None
    approved: bool
    cents: int = Field(ge=0)


class RepairOutcome(Record):
    event_id: str
    appointment: str
    store: str
    observed_at: Timestamp
    outcome: Literal["show", "no_show", "approved", "declined", "unresolved", "cancelled"]
    ro: str | None
    disposition: Literal["mature", "immature", "unlinked", "cancelled"]
    flag: str | None = None
    line: str | None = None
    cents: int = Field(default=0, ge=0)
    supersedes: str | None = None
    intervention: Intervention | None = None

    @model_validator(mode="after")
    def line_scope(self) -> Self:
        if self.disposition == "mature" and self.outcome == "show" and not self.ro:
            raise ValueError("A verified show requires a linked RO")
        if self.outcome in ("approved", "declined") and not (self.ro and self.flag and self.line):
            raise ValueError("Acceptance outcomes require a flag, line and RO")
        return self


class Policy(Record):
    threshold: Unit = 0.75
    minimum: int = Field(default=20, gt=0)
    window: int = Field(default=100, gt=0)
    reopen_minimum: int = Field(default=20, gt=0)

    @model_validator(mode="after")
    def window_support(self) -> Self:
        if self.minimum > self.window:
            raise ValueError("Gate minimum exceeds the issued window")
        return self


class Scope(Record):
    scenario: Scenario
    store: str
    kind: Kind
    arm: str

    @model_validator(mode="after")
    def decision_space(self) -> Self:
        if (self.scenario == "CDK-11") != (self.kind == "acceptance"):
            raise ValueError("Scenario and decision space disagree")
        return self


class Gate(Record):
    scope: Scope
    category: Category
    sequence: int
    state: Literal["OPEN", "CLOSED"]
    verified: int
    issued_recent: int
    final_recent: int
    correct_recent: int
    accuracy: Unit | None
    threshold: Unit
    batch: int
    last_transition: int
    reason: str


class Rank(Record):
    action: str
    confidence: Unit


class Receipt(Record):
    id: str
    scope: Scope
    mode: Literal["replay", "live"]
    case_id: str
    appointment: str
    line: str | None
    issued_at: Timestamp
    category: Category
    factors: Vector
    ranked: tuple[Rank, ...]
    recommended: str
    executed_action: str | None
    gate_at_issue: Gate | None  # only replay captures the gate atomically at issuance
    policy: str
    revision: int
    tier: Literal["SHADOW", "SUGGEST", "ACT"]
    projection_version: str = VERSION


class Evidence(Record):
    """D02/D03 adjudicate the observed intervention before populating supported_action."""

    receipt_id: str
    outcome: RepairOutcome
    supported_action: str | None
    oracle_action: str | None = None  # held-out utility annotation, never used for updates


class Observation(Record):
    receipt_id: str
    event_id: str
    executed_action: str
    oracle_action: str | None
    verdict: Literal["CONFIRM", "OVERRIDE", "NO_LABEL"]
    learned: bool
    revision: int


class LedgerRow(Record):
    cohort: str
    assignment: ArmAssignment
    appointment: str
    date: date
    category: Category
    receipt: str | None
    action: str | None
    verification: str
    outcome: str
    ro: str | None
    attribution: str
    gross_cents: int
    fee_cents: int = Field(ge=0)
    net_cents: int

    @model_validator(mode="after")
    def reconcile(self) -> Self:
        if self.assignment == "holdout" and (
            self.receipt is not None or self.action is not None or self.fee_cents
        ):
            raise ValueError("Holdouts cannot have a receipt, recommendation or fee")
        if self.net_cents != self.gross_cents - self.fee_cents:
            raise ValueError("Ledger amounts do not reconcile")
        return self


class Versioned(Record):
    schema_version: Literal["fixed-ops/1"]


class ColdStartExample(Versioned):
    prior_hash: str
    receipt: Receipt


class Event(Versioned):
    sequence: int = Field(gt=0)
    id: str
    scope: Scope
    category: Category
    at: Timestamp
    mode: Literal["live", "replay"]
    kind: Literal["score", "verify", "gate"]
    projection_ref: str


class Snapshot(Versioned):
    scope: Scope
    sequence: int = Field(ge=0)
    gates: tuple[Gate, ...]
    receipts: tuple[Receipt, ...]


class SessionRequest(Versioned):
    grant: str = Field(repr=False)


class GateView(Record):
    pilot: Gate
    hosted: Gate | None
    source: Literal["live", "replay"]
    observed_at: Timestamp


class GatesResponse(Versioned):
    rows: Annotated[tuple[GateView, ...], Field(min_length=6, max_length=6)]


class FactorStrength(Record):
    factor: str
    spread: Unit | None
    support: int = Field(ge=0)


class RankingResponse(Versioned):
    scope: Scope
    category: Category
    method: str
    revision: int
    rows: Annotated[tuple[FactorStrength, ...], Field(min_length=6, max_length=6)]


class LedgerPage(Versioned):
    scope: Scope
    period: str
    next_cursor: str | None
    rows: tuple[LedgerRow, ...]
    gross_cents: int
    fee_cents: int
    net_cents: int


class ScoreRequest(Versioned):
    scenario: Scenario
    store: str
    kind: Kind
    case_id: str
    idempotency_key: str
    factors: Vector | None = None


class VerifyRequest(Versioned):
    receipt_id: str
    executed_action: str
    observed_at: Timestamp
    outcome_ref: str
    line: str | None
    idempotency_key: str


class ScoreResponse(Versioned):
    receipt: Receipt
    gate_observed_at: Timestamp | None
    observed_gate: Gate | None


class VerifyResponse(Versioned):
    observation: Observation
    gate: Gate
    sequence: int


class Subscribe(Versioned):
    ticket: str = Field(repr=False)
    after_sequence: int = Field(ge=0)


class Metric(Record):
    value: JsonValue
    units: str
    denominator: int | None
    window: str
    source: str
    rounding: str
    evidence: Literal["SOURCED", "SIMULATED", "MODELED", "DESIGN PROPERTY", "NEEDS NEW RUN"]


class ScenarioResult(Versioned):
    scenario: Scenario
    seed: int
    run_id: str
    scorer_version: str
    input_hash: str
    prior_hash: str
    axes_hash: str
    policy: Policy = Field(default_factory=Policy)
    catalog: dict[str, Metric]
    measured: dict[str, Metric] | None
    run_status: Literal["complete", "unavailable"]
    frames: tuple[Event, ...]


class Artifact(Record):
    path: str
    sha256: str
    rows: int = Field(ge=0)


class Manifest(Versioned):
    seed: int
    axes: dict[str, tuple[str, ...]]
    policy: Policy
    sources: dict[str, str]
    axes_hash: str
    policy_hash: str
    scorer_target: str
    rules: dict[str, JsonValue]
    files: dict[str, Artifact]


def read_manifest(path: Path, expected_hash: str | None = None) -> Manifest:
    """Verify the pinned root, schema, axes and each relative input before replay."""
    raw = path.read_bytes()
    if expected_hash is not None and digest(raw) != expected_hash:
        raise ValueError("Input manifest hash mismatch")
    manifest = Manifest.model_validate_json(raw)
    if manifest.policy_hash != digest(canonical(manifest.policy.model_dump())):
        raise ValueError("Incompatible policy digest")
    if manifest.axes != axes() or manifest.axes_hash != digest(canonical(axes())):
        raise ValueError("Incompatible ordered axes")
    for file in manifest.files.values():
        target = (path.parent / file.path).resolve()
        relative = Path(file.path)
        if (
            relative.anchor
            or ".." in relative.parts
            or not target.is_relative_to(path.parent.resolve())
            or digest(target.read_bytes()) != file.sha256
        ):
            raise ValueError(f"Invalid input artifact: {file.path}")
    return manifest


def axes() -> dict[str, tuple[str, ...]]:
    return {
        "categories": CATEGORIES,
        **{k + "_actions": v for k, v in ACTIONS.items()},
        **{k + "_factors": v for k, v in FACTORS.items()},
    }
