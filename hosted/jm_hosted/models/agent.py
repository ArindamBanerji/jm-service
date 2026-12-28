"""Versioned eval agents and their currently assigned spaces."""
from datetime import datetime, timezone
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator, model_validator

from jm_hosted.contracts import MachineId
from jm_hosted.models import SpaceCreate, Wire

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Owner = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Description = Annotated[str, Field(max_length=500)]


class AgentCreate(SpaceCreate):
    version: Label
    owner: Owner
    deployment_env: Label = "staging"
    description: Description | None = None
    oracle_policy: MachineId = "reported"

    @field_validator("name")
    @classmethod
    def require_nonblank_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("Agent name cannot be blank")
        return name


class AgentPatch(Wire):
    version: Label | None = None
    deployment_env: Label | None = None
    description: Description | None = None

    @model_validator(mode="after")
    def reject_null_labels(self) -> Self:
        for field in ("version", "deployment_env"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class AgentRecord(Wire):
    agent_id: UUID
    name: str
    version: str
    owner: str
    deployment_env: str
    description: str | None
    space_id: UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        # SQLite drops the offset when reading a stored UTC timestamp.
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class AgentStats(Wire):
    decisions: int
    accuracy: float | None
    jev_delta: float | None


class AgentSummary(AgentRecord):
    stats: AgentStats
