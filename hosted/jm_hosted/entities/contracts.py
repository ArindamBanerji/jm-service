"""Strict, immutable wire contracts for the entity surface."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import ConfigDict, Field
from jm_hosted.models import Name, Wire

EntityType = Literal["person", "project", "initiative", "system", "customer"]
EventType = Literal["created", "updated", "scored", "verified", "linked", "unlinked"]
EventSource = Literal["api", "connector", "resolution"]


class ImmutableWire(Wire):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EntityCreate(ImmutableWire):
    entity_type: EntityType
    display_name: str = Field(min_length=1, max_length=256)
    external_key: str | None = Field(default=None, min_length=1, max_length=256)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EntityUpdate(ImmutableWire):
    display_name: str | None = Field(default=None, min_length=1, max_length=256)
    metadata: dict[str, Any] | None = None


class EntityResponse(ImmutableWire):
    id: UUID
    entity_type: EntityType
    display_name: str
    external_key: str | None
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class EntityListResponse(ImmutableWire):
    items: list[EntityResponse]
    next_cursor: str | None = None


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
