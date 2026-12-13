"""Typed agent registry contracts shared by storage and the serial join."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID, uuid4

AgentStatus = Literal["active", "suspended", "retired"]
CredentialRole = Literal["scorer", "verifier", "writer"]


@dataclass(frozen=True)
class AgentCreate:
    name: str
    description: str = ""
    allowed_entity_types: tuple[str, ...] = ()
    allowed_categories: tuple[str, ...] = ()
    read_fields: tuple[str, ...] = ()
    gate_overrides: dict[str, int] = field(default_factory=dict)
    agent_id: UUID = field(default_factory=uuid4)


@dataclass(frozen=True)
class AgentPatch:
    expected_revision: int
    status: AgentStatus | None = None
    allowed_entity_types: tuple[str, ...] | None = None
    allowed_categories: tuple[str, ...] | None = None
    read_fields: tuple[str, ...] | None = None
    gate_overrides: dict[str, int] | None = None


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    space_id: str
    key_id: str
    role: CredentialRole | Literal["owner"]
    agent_id: UUID | None = None
    can_verify: bool = False

    @property
    def is_global(self) -> bool:
        return self.agent_id is None


@dataclass(frozen=True)
class AgentView:
    tenant_id: str
    space_id: str
    agent_id: UUID
    name: str
    description: str
    status: AgentStatus
    revision: int
    allowed_entity_types: tuple[str, ...]
    allowed_categories: tuple[str, ...]
    read_fields: tuple[str, ...]
    gate_overrides: dict[str, int]


@dataclass(frozen=True)
class PartitionView:
    tenant_id: str
    space_id: str
    agent_id: UUID
    epoch: int
    map_revision: int
    prior_identity: str
    cold: tuple[tuple[float, ...], ...]
    live: tuple[tuple[float, ...], ...]
    issued_count: int
    verified_count: int
    revision: int
    checkpoint_mac: str


@dataclass(frozen=True)
class IssuedReceipt:
    receipt_id: UUID
    tenant_id: str
    space_id: str
    category: str
    action: str
    factors: tuple[float, ...]
    agent_id: UUID | None
    partition_agent_id: UUID | None
    epoch: int
    map_revision: int
    partition_revision: int
    finalized: bool = False


@dataclass(frozen=True)
class Importance:
    agent_id: UUID
    category: str
    epoch: int
    map_revision: int
    decisions_analyzed: int
    factors: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class Gate:
    agent_id: UUID
    category: str
    verified: int
    minimum_verified: int
    status: Literal["OPEN", "CLOSED"]
    reason_codes: tuple[str, ...]
