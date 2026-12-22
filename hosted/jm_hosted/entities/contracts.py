"""Strict, immutable wire contracts for the entity surface."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator
from jm_hosted.models import Name, Wire

EntityType = Literal["person", "project", "initiative", "system", "customer"]
EventType = Literal["created", "updated", "scored", "verified", "linked", "unlinked"]
EventSource = Literal["api", "connector", "resolution"]


class ImmutableWire(Wire):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EntityCreate(ImmutableWire):
    entity_type: EntityType
    display_name: str | None = Field(default=None, min_length=1, max_length=256)
    external_key: str | None = Field(default=None, min_length=1, max_length=256)
    space_id: UUID | None = None
    external_id: UUID | None = None
    state: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_legacy_or_state(self) -> "EntityCreate":
        if self.display_name is None and self.state is None:
            raise ValueError("display_name or state is required")
        return self


class EntityUpdate(ImmutableWire):
    display_name: str | None = Field(default=None, min_length=1, max_length=256)
    metadata: dict[str, Any] | None = None
    state: dict[str, Any] | None = None


class EntityResponse(ImmutableWire):
    id: UUID
    entity_type: EntityType
    display_name: str
    external_key: str | None
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    space_id: UUID | None = None
    external_id: UUID | None = None
    state: dict[str, Any] = Field(default_factory=dict)
    revision: int = 1
    last_seq: int = 0


class EntityListResponse(ImmutableWire):
    items: list[EntityResponse]
    next_cursor: str | None = None
    entities: list[dict[str, Any]] = Field(default_factory=list)


class TimelineEvent(ImmutableWire):
    id: UUID | None = None
    event_type: EventType
    event_data: dict[str, Any] = Field(default_factory=dict)
    source: EventSource
    created_at: datetime | None = None


class TimelineResponse(ImmutableWire):
    events: list[TimelineEvent]
    next_cursor: str | None = None


class EntityLinkCreate(ImmutableWire):
    target_entity_id: UUID
    link_type: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]{0,63}$")
    confidence: float | None = Field(default=None, ge=0, le=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EntityLinkResponse(ImmutableWire):
    id: UUID
    source_entity_id: UUID
    target_entity_id: UUID
    link_type: str
    confidence: float | None
    metadata: dict[str, Any]
    created_at: datetime


class EntityConfigCreate(ImmutableWire):
    space_id: UUID
    factor_map: dict[str, Name]
    extractor_version: int = Field(default=1, ge=1)


class EntityConfigResponse(ImmutableWire):
    id: UUID
    entity_id: UUID
    space_id: UUID
    factor_map: dict[str, str]
    extractor_version: int
    created_at: datetime
    updated_at: datetime


class UpsertRow(ImmutableWire):
    entity_type: EntityType
    external_id: UUID
    if_revision: int = Field(strict=True, ge=0)
    state: dict[str, Any]
    space_id: UUID | None = None


class BatchIn(ImmutableWire):
    items: list[UpsertRow] = Field(min_length=1, max_length=500)


class BatchOut(ImmutableWire):
    created: int
    updated: int
    unchanged: int


class LinkedEntity(ImmutableWire):
    relationship: Literal["intake", "parent", "member"]
    direction: Literal["out", "in"]
    aggregate: Literal["unique", "mean", "min", "max"] = "unique"
    limit: int = Field(default=1, ge=1, le=32)


class FieldSpec(ImmutableWire):
    linked_entity: LinkedEntity | None = None
    path: str
    kind: Literal["number", "boolean", "enum", "number_list"]
    minimum: float | None = None
    maximum: float | None = None
    choices: list[str] = Field(default_factory=list, max_length=64)


class SimpleMap(ImmutableWire):
    entity_type: str = Field(min_length=1, max_length=64)
    category: str = Field(min_length=1, max_length=128)
    factors: dict[str, str]


class MapIn(ImmutableWire):
    fields: dict[str, list[FieldSpec]] = Field(default_factory=dict)
    mappings: list[SimpleMap] = Field(default_factory=list, max_length=256)


class MapView(MapIn):
    revision: int = Field(strict=True, ge=0)
