"""In-memory V3 agent registry and partition reference implementation.

The serial join can replace the dictionaries with the migration tables while
retaining these admission, attribution and checkpoint rules.
"""
from __future__ import annotations

from dataclasses import replace
from math import isfinite
from collections.abc import Iterable
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from jm_hosted.agents.models import (
    AgentCreate, AgentPatch, AgentView, Gate, Importance, IssuedReceipt,
    PartitionView, Principal,
)
from jm_hosted.agents.security import checkpoint_mac, state_hash, verify_checkpoint


class AgentError(ValueError):
    """Invalid registry, credential, partition or receipt operation."""


class AgentPermissionError(AgentError):
    """A valid principal lacks the requested agent scope."""


class AgentRegistry:
    """Reference registry with the invariants required by durable storage."""

    def __init__(self, *, secret: bytes = b"jm-v3-agent-development-secret") -> None:
        self.secret = secret
        self.agents: dict[tuple[str, str, UUID], AgentView] = {}
        self.credentials: dict[tuple[str, str], Principal] = {}
        self.partitions: dict[tuple[str, str, UUID, int, int], PartitionView] = {}
        self.global_partitions: dict[tuple[str, str, int, int], PartitionView] = {}
        self.receipts: dict[UUID, IssuedReceipt] = {}
        self._trained: set[UUID] = set()
        self._global_trained: set[UUID] = set()

    @staticmethod
    def _scope(values: Iterable[str], label: str) -> tuple[str, ...]:
        result = tuple(dict.fromkeys(str(value).strip() for value in values))
        if any(not value or len(value) > 128 for value in result):
            raise AgentError(f"invalid {label}")
        return result

    def register(self, tenant_id: str, space_id: str, data: AgentCreate) -> AgentView:
        name = data.name.strip()
        if not name or len(name) > 128:
            raise AgentError("invalid agent name")
        if any(agent.space_id == space_id and agent.name == name and agent.status != "retired"
               for agent in self.agents.values()):
            raise AgentError("agent name already exists")
        if len(self.list(tenant_id, space_id)) >= 64:
            raise AgentError("agent limit exceeded")
        entity_types = self._scope(data.allowed_entity_types, "entity types")
        categories = self._scope(data.allowed_categories, "categories")
        fields = self._scope(data.read_fields, "read fields")
        overrides = {str(k): max(0, int(v)) for k, v in data.gate_overrides.items()}
        view = AgentView(
            tenant_id=tenant_id, space_id=space_id, agent_id=data.agent_id,
            name=name, description=data.description[:512], status="active", revision=1,
            allowed_entity_types=entity_types, allowed_categories=categories,
            read_fields=fields, gate_overrides=overrides,
        )
        self.agents[tenant_id, space_id, view.agent_id] = view
        return view

    def patch(self, tenant_id: str, space_id: str, agent_id: UUID, data: AgentPatch) -> AgentView:
        key = tenant_id, space_id, agent_id
        current = self.agents.get(key)
        if current is None or current.status == "retired":
            raise AgentError("agent not found")
        if current.revision != data.expected_revision:
            raise AgentError("stale agent revision")
        status = data.status or current.status
        if status not in {"active", "suspended", "retired"}:
            raise AgentError("invalid agent status")
        if status == "retired":
            retired = replace(current, status="retired", revision=current.revision + 1)
            self.agents[key] = retired
            for credential_key, principal in list(self.credentials.items()):
                if principal.agent_id == agent_id and credential_key[0] == tenant_id:
                    del self.credentials[credential_key]
            return retired
        updated = replace(
            current, status=status, revision=current.revision + 1,
            allowed_entity_types=current.allowed_entity_types if data.allowed_entity_types is None
            else self._scope(data.allowed_entity_types, "entity types"),
            allowed_categories=current.allowed_categories if data.allowed_categories is None
            else self._scope(data.allowed_categories, "categories"),
            read_fields=current.read_fields if data.read_fields is None
            else self._scope(data.read_fields, "read fields"),
            gate_overrides=current.gate_overrides if data.gate_overrides is None
            else {str(k): max(0, int(v)) for k, v in data.gate_overrides.items()},
        )
        self.agents[key] = updated
        return updated

    def list(self, tenant_id: str, space_id: str, *, include_retired: bool = False) -> list[AgentView]:
        rows = [agent for (tenant, space, _), agent in self.agents.items()
                if tenant == tenant_id and space == space_id and (include_retired or agent.status != "retired")]
        return sorted(rows, key=lambda row: str(row.agent_id))

    def bind_key(
        self,
        tenant_id: str,
        space_id: str,
        agent_id: UUID,
        key_id: str,
        *,
        role: str = "scorer",
        can_verify: bool = False,
        key_tenant_id: str | None = None,
    ) -> Principal:
        if key_tenant_id is not None and key_tenant_id != tenant_id:
            raise AgentPermissionError("credential belongs to another tenant")
        agent = self.agents.get((tenant_id, space_id, agent_id))
        if agent is None or agent.status == "retired":
            raise AgentError("agent not found")
        if role not in {"scorer", "verifier", "writer"}:
            raise AgentError("invalid credential role")
        key = tenant_id, key_id
        if key in self.credentials and self.credentials[key].agent_id != agent_id:
            raise AgentError("credential is already bound")
        principal = Principal(
            tenant_id, space_id, key_id,
            cast(Literal["scorer", "verifier", "writer"], role),
            agent_id, can_verify or role == "verifier",
        )
        self.credentials[key] = principal
        return principal

    def rotate_key(self, tenant_id: str, space_id: str, agent_id: UUID, old_key: str, new_key: str,
                   *, role: str = "scorer", can_verify: bool = False) -> Principal:
        old = self.credentials.get((tenant_id, old_key))
        if old is None or old.agent_id != agent_id or old.space_id != space_id:
            raise AgentError("old credential is not bound to this agent")
        del self.credentials[(tenant_id, old_key)]
        return self.bind_key(tenant_id, space_id, agent_id, new_key, role=role, can_verify=can_verify)

    def authenticate(
        self,
        tenant_id: str,
        space_id: str,
        key_id: str,
        supplied_agent_id: UUID | None = None,
        *,
        owner: bool = False,
    ) -> Principal:
        bound = self.credentials.get((tenant_id, key_id))
        if bound is None:
            if supplied_agent_id is not None:
                raise AgentPermissionError("agent id requires a bound credential")
            if not owner:
                raise AgentPermissionError("credential is not bound")
            return Principal(tenant_id, space_id, key_id, "owner")
        if bound.space_id != space_id:
            raise AgentPermissionError("credential is bound to another space")
        if supplied_agent_id != bound.agent_id:
            raise AgentPermissionError("agent id does not match credential binding")
        agent = self.agents[(tenant_id, space_id, cast(UUID, bound.agent_id))]
        if agent.status != "active":
            raise AgentPermissionError("agent is suspended or retired")
        return bound

    def authorize(self, principal: Principal, *, category: str, entity_type: str | None = None,
                  fields: Iterable[str] = (), write: bool = False) -> None:
        if principal.agent_id is None:
            return
        agent = self.agents.get((principal.tenant_id, principal.space_id, principal.agent_id))
        if agent is None or agent.status != "active":
            raise AgentPermissionError("agent is not active")
        if category not in agent.allowed_categories:
            raise AgentPermissionError("category is outside agent scope")
        if entity_type is not None and entity_type not in agent.allowed_entity_types:
            raise AgentPermissionError("entity type is outside agent scope")
        if not set(fields).issubset(set(agent.read_fields)):
            raise AgentPermissionError("field is outside agent scope")
        if write and principal.role != "writer":
            raise AgentPermissionError("writer capability is required")

    @staticmethod
    def _matrix(values: Iterable[Iterable[float]]) -> tuple[tuple[float, ...], ...]:
        matrix = tuple(tuple(float(value) for value in row) for row in values)
        if not matrix or not matrix[0] or any(len(row) != len(matrix[0]) for row in matrix):
            raise AgentError("partition tensor shape is invalid")
        if any(not isfinite(value) or not 0 <= value <= 1 for row in matrix for value in row):
            raise AgentError("partition tensor contains an invalid value")
        return matrix

    def ensure_partition(
        self, principal: Principal, *, epoch: int, map_revision: int,
        prior: Iterable[Iterable[float]], prior_identity: str,
    ) -> PartitionView:
        if principal.agent_id is None:
            raise AgentError("global receipts do not create agent partitions")
        key = (principal.tenant_id, principal.space_id, principal.agent_id, epoch, map_revision)
        found = self.partitions.get(key)
        if found is not None:
            self._verify(found)
            return found
        cold = self._matrix(prior)
        mac = checkpoint_mac(
            {"cold": cold, "live": cold, "issued_count": 0, "verified_count": 0, "revision": 0},
            tenant_id=principal.tenant_id, space_id=principal.space_id, agent_id=str(principal.agent_id),
            epoch=epoch, map_revision=map_revision, prior_identity=prior_identity, secret=self.secret,
        )
        created = PartitionView(
            principal.tenant_id, principal.space_id, principal.agent_id, epoch, map_revision,
            prior_identity, cold, cold, 0, 0, 0, mac,
        )
        self.partitions[key] = created
        return created

    def _verify(self, partition: PartitionView) -> None:
        verify_checkpoint(
            {"cold": partition.cold, "live": partition.live, "issued_count": partition.issued_count,
             "verified_count": partition.verified_count, "revision": partition.revision},
            partition.checkpoint_mac, tenant_id=partition.tenant_id, space_id=partition.space_id,
            agent_id=str(partition.agent_id), epoch=partition.epoch, map_revision=partition.map_revision,
            prior_identity=partition.prior_identity, secret=self.secret,
        )

    def _seal(self, partition: PartitionView) -> PartitionView:
        return replace(partition, checkpoint_mac=checkpoint_mac(
            {"cold": partition.cold, "live": partition.live, "issued_count": partition.issued_count,
             "verified_count": partition.verified_count, "revision": partition.revision},
            tenant_id=partition.tenant_id, space_id=partition.space_id,
            agent_id=str(partition.agent_id), epoch=partition.epoch,
            map_revision=partition.map_revision, prior_identity=partition.prior_identity,
            secret=self.secret,
        ))

    def _ensure_global(
        self, principal: Principal, *, epoch: int, map_revision: int,
        prior: Iterable[Iterable[float]], prior_identity: str,
    ) -> PartitionView:
        key = principal.tenant_id, principal.space_id, epoch, map_revision
        found = self.global_partitions.get(key)
        if found is not None:
            self._verify(found)
            return found
        cold = self._matrix(prior)
        global_id = UUID(int=0)
        created = PartitionView(
            principal.tenant_id, principal.space_id, global_id, epoch, map_revision,
            prior_identity, cold, cold, 0, 0, 0, "",
        )
        created = self._seal(created)
        self.global_partitions[key] = created
        return created

    def issue(
        self,
        principal: Principal,
        *,
        category: str,
        entity_type: str | None,
        factors: Iterable[float],
        actions: tuple[str, ...],
        epoch: int,
        map_revision: int,
        prior: Iterable[Iterable[float]],
        prior_identity: str,
        legacy_agent_id: UUID | None = None,
    ) -> IssuedReceipt:
        if len(actions) < 2 or len(actions) != len(tuple(actions)):
            raise AgentError("partition actions are invalid")
        values = tuple(float(value) for value in factors)
        if any(not isfinite(value) or not 0 <= value <= 1 for value in values):
            raise AgentError("factors must be finite units")
        self.authorize(principal, category=category, entity_type=entity_type)
        partition_agent_id = principal.agent_id
        partition_revision = 0
        if partition_agent_id is not None:
            partition = self.ensure_partition(
                principal, epoch=epoch, map_revision=map_revision,
                prior=prior, prior_identity=prior_identity,
            )
            if len(values) != len(partition.live[0]):
                raise AgentError("factor shape does not match partition")
            partition_revision = partition.revision
            action_index = min(range(len(actions)), key=lambda index: (
                sum((values[factor] - partition.live[index][factor]) ** 2
                    for factor in range(len(values))), index))
        else:
            partition = self._ensure_global(
                principal, epoch=epoch, map_revision=map_revision,
                prior=prior, prior_identity=prior_identity,
            )
            if len(values) != len(partition.live[0]):
                raise AgentError("factor shape does not match partition")
            partition_revision = partition.revision
            action_index = min(range(len(actions)), key=lambda index: (
                sum((values[factor] - partition.live[index][factor]) ** 2
                    for factor in range(len(values))), index))
        receipt = IssuedReceipt(
            receipt_id=uuid4(), tenant_id=principal.tenant_id, space_id=principal.space_id,
            category=category, action=actions[action_index], factors=values,
            agent_id=legacy_agent_id if legacy_agent_id is not None else principal.agent_id,
            partition_agent_id=partition_agent_id, epoch=epoch, map_revision=map_revision,
            partition_revision=partition_revision,
        )
        self.receipts[receipt.receipt_id] = receipt
        if partition_agent_id is not None:
            agent_key = principal.tenant_id, principal.space_id, partition_agent_id, epoch, map_revision
            partition = self.partitions[agent_key]
            issued = replace(partition, issued_count=partition.issued_count + 1)
            self.partitions[agent_key] = self._seal(issued)
        else:
            global_key = principal.tenant_id, principal.space_id, epoch, map_revision
            self.global_partitions[global_key] = self._seal(replace(
                self.global_partitions[global_key],
                issued_count=self.global_partitions[global_key].issued_count + 1,
            ))
        return receipt

    def verify(self, principal: Principal, receipt_id: UUID, *, actual_action: str,
               actions: tuple[str, ...], eligible: bool = True) -> IssuedReceipt:
        receipt = self.receipts.get(receipt_id)
        if receipt is None or receipt.tenant_id != principal.tenant_id or receipt.space_id != principal.space_id:
            raise AgentError("receipt not found")
        if receipt.finalized:
            return receipt
        if not principal.can_verify and principal.role not in {"owner", "verifier"}:
            raise AgentPermissionError("verifier capability is required")
        if actual_action not in actions:
            raise AgentError("action is outside partition geometry")
        if not eligible:
            finalized = replace(receipt, finalized=True)
            self.receipts[receipt_id] = finalized
            return finalized
        if receipt.partition_agent_id is None:
            global_key = receipt.tenant_id, receipt.space_id, receipt.epoch, receipt.map_revision
            partition = self.global_partitions[global_key]
        else:
            agent_key = (receipt.tenant_id, receipt.space_id, receipt.partition_agent_id,
                         receipt.epoch, receipt.map_revision)
            partition = self.partitions[agent_key]
        self._verify(partition)
        action_index = actions.index(actual_action)
        live = [list(row) for row in partition.live]
        eta = 0.05
        for index, factor in enumerate(receipt.factors):
            live[action_index][index] += eta * (factor - live[action_index][index])
        updated_live = self._matrix(live)
        updated = replace(
            partition, live=updated_live, verified_count=partition.verified_count + 1,
            revision=partition.revision + 1,
        )
        updated = self._seal(updated)
        if receipt.partition_agent_id is None:
            self.global_partitions[global_key] = updated
            self._global_trained.add(receipt_id)
        else:
            self.partitions[agent_key] = updated
            self._trained.add(receipt_id)
        finalized = replace(receipt, finalized=True)
        self.receipts[receipt_id] = finalized
        return finalized

    def importance(self, principal: Principal, *, agent_id: UUID, category: str,
                   epoch: int, map_revision: int, factors: tuple[str, ...],
                   minimum_support: int = 20) -> Importance:
        if principal.agent_id != agent_id and principal.role != "owner":
            raise AgentPermissionError("agent importance is self-scoped")
        if principal.agent_id == agent_id:
            self.authorize(principal, category=category)
        key = principal.tenant_id, principal.space_id, agent_id, epoch, map_revision
        partition = self.partitions.get(key)
        if partition is None:
            return Importance(agent_id, category, epoch, map_revision, 0, ())
        self._verify(partition)
        support = partition.verified_count
        if support < minimum_support:
            return Importance(agent_id, category, epoch, map_revision, support, ())
        items: list[dict[str, Any]] = []
        for index, name in enumerate(factors):
            displacement = sum(abs(row[index] - partition.cold[action][index])
                               for action, row in enumerate(partition.live)) / len(partition.live)
            items.append({"factor": name, "displacement": displacement,
                          "absolute_displacement": displacement})
        items.sort(key=lambda item: (-item["absolute_displacement"], item["factor"]))
        return Importance(agent_id, category, epoch, map_revision, support, tuple(items))

    def gate(self, principal: Principal, *, agent_id: UUID, category: str) -> Gate:
        if principal.agent_id != agent_id and principal.role != "owner":
            raise AgentPermissionError("agent gate is self-scoped")
        if principal.agent_id == agent_id:
            self.authorize(principal, category=category)
        agent = self.agents.get((principal.tenant_id, principal.space_id, agent_id))
        if agent is None:
            raise AgentError("agent not found")
        minimum = agent.gate_overrides.get(category, 20)
        verified = sum(
            partition.verified_count for key, partition in self.partitions.items()
            if key[:3] == (principal.tenant_id, principal.space_id, agent_id)
            and self._category_support(partition, category)
        )
        status = cast(Literal["OPEN", "CLOSED"], "OPEN" if verified >= minimum else "CLOSED")
        reasons = () if status == "OPEN" else ("insufficient_agent_support",)
        return Gate(agent_id, category, verified, minimum, status, reasons)

    def _category_support(self, partition: PartitionView, category: str) -> bool:
        return any(receipt.partition_agent_id == partition.agent_id
                   and receipt.category == category and receipt.epoch == partition.epoch
                   for receipt in self.receipts.values())

    def checkpoint_hashes(self, tenant_id: str, space_id: str, agent_id: UUID,
                         epoch: int, map_revision: int) -> dict[str, str]:
        if agent_id.int == 0:
            partition = self.global_partitions[(tenant_id, space_id, epoch, map_revision)]
        else:
            partition = self.partitions[(tenant_id, space_id, agent_id, epoch, map_revision)]
        self._verify(partition)
        return {"cold": state_hash(partition.cold), "live": state_hash(partition.live),
                "partition": state_hash({
                    "agent": str(agent_id), "epoch": epoch, "map_revision": map_revision,
                    "live": partition.live, "revision": partition.revision,
                })}

    def restore_partition(self, partition: PartitionView) -> None:
        self._verify(partition)
        key = (partition.tenant_id, partition.space_id, partition.agent_id,
               partition.epoch, partition.map_revision)
        self.partitions[key] = partition


__all__ = ["AgentError", "AgentPermissionError", "AgentRegistry"]
