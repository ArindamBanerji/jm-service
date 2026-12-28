"""Immutable models for the jm-service response contract."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=128)]
Opaque = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Reference(Wire):
    reference_id: Opaque
    reference_tags: list[Opaque] = Field(default_factory=list, max_length=5)


class SpaceConfig(Wire):
    name: Name
    categories: list[Name] = Field(min_length=1, max_length=32)
    actions: list[Name] = Field(min_length=2, max_length=32)
    factors: list[Name] = Field(min_length=1, max_length=64)
    prior: list[Unit] | None = None
    oracle_policy: Name


class Space(Wire):
    id: UUID
    config: SpaceConfig
    revision: int


EntityType = Literal["person", "project", "initiative", "system", "customer"]
EventType = Literal["created", "updated", "scored", "verified", "linked", "unlinked"]
EventSource = Literal["api", "connector", "resolution"]


class Entity(Wire):
    id: UUID
    entity_type: EntityType
    display_name: str
    external_key: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: AwareDatetime
    updated_at: AwareDatetime
    space_id: UUID | None = None
    external_id: UUID | None = None
    state: dict[str, Any] = Field(default_factory=dict)
    revision: int = Field(default=1, ge=1)
    last_seq: int = Field(default=0, ge=0)


class EntityPatch(Wire):
    display_name: str | None = Field(default=None, min_length=1, max_length=256)
    metadata: dict[str, Any] | None = None
    state: dict[str, Any] | None = None


class EntityPage(Wire):
    items: list[Entity]
    next_cursor: str | None = None


class TimelineEvent(Wire):
    id: UUID | None = None
    event_type: EventType
    event_data: dict[str, Any] = Field(default_factory=dict)
    source: EventSource
    created_at: AwareDatetime | None = None


class TimelinePage(Wire):
    events: list[TimelineEvent]
    next_cursor: str | None = None


class EntityConfig(Wire):
    id: UUID
    entity_id: UUID
    space_id: UUID
    factor_map: dict[str, str]
    extractor_version: int = Field(ge=1)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class LinkedEntity(Wire):
    relationship: Literal["intake", "parent", "member"]
    direction: Literal["out", "in"]
    aggregate: Literal["unique", "mean", "min", "max"] = "unique"
    limit: int = Field(default=1, ge=1, le=32)


class FieldSpec(Wire):
    linked_entity: LinkedEntity | None = None
    path: str
    kind: Literal["number", "boolean", "enum", "number_list"]
    minimum: float | None = None
    maximum: float | None = None
    choices: list[str] = Field(default_factory=list, max_length=64)


class SimpleMap(Wire):
    entity_type: str = Field(min_length=1, max_length=64)
    category: str = Field(min_length=1, max_length=128)
    factors: dict[str, str]


class EntityMap(Wire):
    fields: dict[str, list[FieldSpec]] = Field(default_factory=dict)
    mappings: list[SimpleMap] = Field(default_factory=list, max_length=256)
    revision: int = Field(ge=0)


class EntityLink(Wire):
    id: UUID
    source_entity_id: UUID
    target_entity_id: UUID
    link_type: str
    confidence: float | None = Field(default=None, ge=0, le=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: AwareDatetime


class EntityBatchResult(Wire):
    created: int = Field(ge=0)
    updated: int = Field(ge=0)
    unchanged: int = Field(ge=0)


class Ranked(Wire):
    action: Name
    probability: Unit
    distance: float


class Score(Wire):
    task_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    receipt_id: UUID
    action: Name
    ranked: list[Ranked]
    confidence: Unit
    category: Name
    tier: Literal["SHADOW", "PROPOSE", "ACT"]
    revision: int
    feedback_url: str | None = None
    uncertainty_score: Unit | None = None  # Older saved scores did not measure this.
    propagated_factors: dict[str, Unit] = Field(default_factory=dict)
    entity_offset: float = 0.0
    entity_count: int = Field(default=0, ge=0)
    entity_stats: dict[str, float | int] | None = None


class Gate(Wire):
    category: Name
    verified: int
    alpha: Unit
    q: Unit | None
    signal: float
    theta: float | None
    status: Literal["OPEN", "CLOSED"]
    evidence_basis: Literal["reported", "attested", "mixed"] | None = None
    reported_count: int = Field(default=0, ge=0)
    attested_count: int = Field(default=0, ge=0)


class GateView(Wire):
    revision: int
    categories: list[Gate]


class Verification(Wire):
    receipt_id: UUID
    evidence_id: Name
    verdict: Literal["CONFIRM", "OVERRIDE", "NO_LABEL"]
    resolved_action: Name | None
    gate: Gate
    learned: bool
    revision: int
    evidence_source: Literal["reported", "attested"] | None = None


class Jev(Wire):
    scored: int
    paired: int
    coverage: Unit | None
    cold_accuracy: Unit | None
    learned_accuracy: Unit | None
    delta: float | None
    catchup_n: int | None


class Usage(Wire):
    month: date
    plan: Literal["explorer", "builder", "volume", "volume_full", "enterprise"]
    scored: int
    verified: int
    quota: int | None
    accrued_usd: str


class LedgerEntry(Wire):
    reference_id: Opaque
    reference_tags: list[Opaque] = Field(max_length=5)
    factors: list[Unit] | None = None
    event_id: UUID
    at: AwareDatetime
    kind: Literal["score", "verification"]
    data: Score | Verification


class DreamRule(Wire):
    id: UUID
    space_id: UUID
    name: Name
    rule_version: int = Field(ge=1)
    rule_type: Literal["stale_field_decay", "recompute"]
    definition: dict[str, Any]
    status: Literal["active", "disabled"]


class DreamRun(Wire):
    id: UUID
    space_id: UUID
    rule_id: UUID
    rule_version: int = Field(ge=1)
    epoch: int = Field(ge=0)
    trigger: Literal["manual", "scheduled", "catchup"]
    status: Literal["queued", "running", "completed", "failed", "cancelled", "skipped"]
    scheduled_for: AwareDatetime | None = None
    created_at: AwareDatetime | None = None


class DreamSchedule(Wire):
    id: UUID
    space_id: UUID
    rule_id: UUID
    interval_seconds: int = Field(ge=60, le=604800)
    enabled: bool
    next_run_at: AwareDatetime | None = None
    revision: int = Field(ge=1)


T = TypeVar("T")


class Page(Wire, Generic[T]):
    items: list[T]
    next_cursor: str | None
