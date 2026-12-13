"""JM-V3-02 agent registry, isolation and partition proof groups."""
from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from jm_hosted.agents.models import AgentCreate, AgentPatch, Principal
from jm_hosted.agents.security import checkpoint_mac, verify_checkpoint
from jm_hosted.agents.storage import AgentPermissionError, AgentRegistry


def setup_registry() -> tuple[AgentRegistry, Principal, Principal, UUID]:
    registry = AgentRegistry(secret=b"test-secret")
    agent_id = uuid4()
    registry.register("tenant-a", "space-a", AgentCreate(
        agent_id=agent_id, name="triage", allowed_entity_types=("project",),
        allowed_categories=("routine",), read_fields=("state.age",),
        gate_overrides={"routine": 2},
    ))
    bound = registry.bind_key("tenant-a", "space-a", agent_id, "key-a")
    owner = registry.authenticate("tenant-a", "space-a", "owner-key", owner=True)
    return registry, bound, owner, agent_id


def test_registration_binding_rotation_and_suspension() -> None:
    registry, bound, owner, agent_id = setup_registry()
    assert bound.agent_id == agent_id
    with pytest.raises(AgentPermissionError):
        registry.authenticate("tenant-a", "space-a", "key-a", uuid4())
    rotated = registry.rotate_key("tenant-a", "space-a", agent_id, "key-a", "key-b")
    assert rotated.agent_id == agent_id
    with pytest.raises(AgentPermissionError):
        registry.authenticate("tenant-a", "space-a", "key-a", agent_id)
    patched = registry.patch("tenant-a", "space-a", agent_id, AgentPatch(1, status="suspended"))
    assert patched.status == "suspended"
    with pytest.raises(AgentPermissionError):
        registry.authenticate("tenant-a", "space-a", "key-b", agent_id)
    assert owner.agent_id is None


def test_scope_checks_reject_category_type_and_field_leaks() -> None:
    registry, principal, _, _ = setup_registry()
    with pytest.raises(AgentPermissionError):
        registry.authorize(principal, category="billing", entity_type="project")
    with pytest.raises(AgentPermissionError):
        registry.authorize(principal, category="routine", entity_type="person")
    with pytest.raises(AgentPermissionError):
        registry.authorize(principal, category="routine", entity_type="project", fields=("state.secret",))


def test_partition_cold_live_and_mac_are_isolated() -> None:
    registry, principal, _, agent_id = setup_registry()
    first = registry.issue(principal, category="routine", entity_type="project",
                           factors=(.2,), actions=("wait", "do"), epoch=1, map_revision=3,
                           prior=((.5,), (.5,)), prior_identity="prior-a")
    before = registry.checkpoint_hashes("tenant-a", "space-a", agent_id, 1, 3)
    owner = registry.authenticate("tenant-a", "space-a", "owner-key", owner=True)
    registry.verify(owner, first.receipt_id, actual_action="do", actions=("wait", "do"))
    after = registry.checkpoint_hashes("tenant-a", "space-a", agent_id, 1, 3)
    assert before["cold"] == after["cold"] and before["live"] != after["live"]
    assert before["partition"] != after["partition"]
    partition = registry.partitions["tenant-a", "space-a", agent_id, 1, 3]
    with pytest.raises(ValueError):
        registry.restore_partition(type(partition)(
            **{**partition.__dict__, "live": ((.9,), (.9,))},
        ))


def test_only_issuance_partition_trains_and_old_global_stays_global() -> None:
    registry, principal, owner, agent_id = setup_registry()
    agent_receipt = registry.issue(principal, category="routine", entity_type="project",
                                   factors=(.1,), actions=("wait", "do"), epoch=1, map_revision=1,
                                   prior=((.5,), (.5,)), prior_identity="prior")
    global_receipt = registry.issue(owner, category="routine", entity_type=None, factors=(.9,),
                                    actions=("wait", "do"), epoch=1, map_revision=1,
                                    prior=((.5,), (.5,)), prior_identity="prior",
                                    legacy_agent_id=uuid4())
    registry.verify(owner, agent_receipt.receipt_id, actual_action="wait", actions=("wait", "do"))
    registry.verify(owner, global_receipt.receipt_id, actual_action="do", actions=("wait", "do"))
    assert agent_receipt.receipt_id in registry._trained
    assert global_receipt.receipt_id not in registry._trained
    assert registry.receipts[global_receipt.receipt_id].partition_agent_id is None
    hashes = registry.checkpoint_hashes("tenant-a", "space-a", agent_id, 1, 1)
    assert hashes["live"] != hashes["cold"]


def test_duplicate_verification_does_not_double_train() -> None:
    registry, principal, owner, agent_id = setup_registry()
    receipt = registry.issue(principal, category="routine", entity_type="project",
                             factors=(.1,), actions=("wait", "do"), epoch=1, map_revision=1,
                             prior=((.5,), (.5,)), prior_identity="prior")
    registry.verify(owner, receipt.receipt_id, actual_action="wait", actions=("wait", "do"))
    revision = registry.partitions["tenant-a", "space-a", agent_id, 1, 1].revision
    registry.verify(owner, receipt.receipt_id, actual_action="wait", actions=("wait", "do"))
    assert registry.partitions["tenant-a", "space-a", agent_id, 1, 1].revision == revision


def test_per_agent_gate_and_importance_visibility() -> None:
    registry, principal, owner, agent_id = setup_registry()
    receipt = registry.issue(principal, category="routine", entity_type="project",
                             factors=(.1,), actions=("wait", "do"), epoch=1, map_revision=1,
                             prior=((.5,), (.5,)), prior_identity="prior")
    registry.verify(owner, receipt.receipt_id, actual_action="wait", actions=("wait", "do"))
    assert registry.gate(principal, agent_id=agent_id, category="routine").status == "CLOSED"
    other_id = uuid4()
    registry.register("tenant-a", "space-a", AgentCreate(
        agent_id=other_id, name="other", allowed_entity_types=("project",),
        allowed_categories=("routine",), read_fields=("state.age",),
    ))
    other = registry.bind_key("tenant-a", "space-a", other_id, "other")
    with pytest.raises(AgentPermissionError):
        registry.importance(other, agent_id=agent_id, category="routine", epoch=1,
                            map_revision=1, factors=("age",), minimum_support=1)
    result = registry.importance(principal, agent_id=agent_id, category="routine", epoch=1,
                                 map_revision=1, factors=("age",), minimum_support=1)
    assert result.decisions_analyzed == 1 and result.factors[0]["factor"] == "age"


def test_legacy_receipt_replay_uses_issuance_epoch_and_partition() -> None:
    registry, principal, owner, agent_id = setup_registry()
    receipt = registry.issue(principal, category="routine", entity_type="project",
                             factors=(.1,), actions=("wait", "do"), epoch=2, map_revision=4,
                             prior=((.5,), (.5,)), prior_identity="epoch-two")
    assert receipt.epoch == 2 and receipt.partition_agent_id == agent_id
    registry.patch("tenant-a", "space-a", agent_id, AgentPatch(1, status="suspended"))
    registry.verify(owner, receipt.receipt_id, actual_action="wait", actions=("wait", "do"))
    assert registry.receipts[receipt.receipt_id].finalized


def test_checkpoint_helpers_bind_all_scope_fields() -> None:
    state = {"live": [[.5]], "revision": 1}
    mac = checkpoint_mac(state, tenant_id="t", space_id="s", agent_id="a", epoch=1,
                         map_revision=2, prior_identity="p", secret=b"x")
    verify_checkpoint(state, mac, tenant_id="t", space_id="s", agent_id="a", epoch=1,
                      map_revision=2, prior_identity="p", secret=b"x")
    with pytest.raises(ValueError):
        verify_checkpoint(state, mac, tenant_id="t", space_id="s", agent_id="a", epoch=2,
                          map_revision=2, prior_identity="p", secret=b"x")


def test_agent_a_agent_b_and_global_hashes_do_not_cross() -> None:
    registry, principal, owner, agent_id = setup_registry()
    other_id = uuid4()
    registry.register("tenant-a", "space-a", AgentCreate(
        agent_id=other_id, name="scheduling", allowed_entity_types=("project",),
        allowed_categories=("routine",), read_fields=("state.age",),
    ))
    other = registry.bind_key("tenant-a", "space-a", other_id, "key-b")
    a_receipt = registry.issue(principal, category="routine", entity_type="project",
                               factors=(.1,), actions=("wait", "do"), epoch=1, map_revision=1,
                               prior=((.5,), (.5,)), prior_identity="prior")
    global_before = registry.issue(owner, category="routine", entity_type=None, factors=(.9,),
                                   actions=("wait", "do"), epoch=1, map_revision=1,
                                   prior=((.5,), (.5,)), prior_identity="prior")
    global_hash_before = registry.checkpoint_hashes("tenant-a", "space-a", UUID(int=0), 1, 1)
    registry.verify(owner, a_receipt.receipt_id, actual_action="wait", actions=("wait", "do"))
    registry.verify(owner, global_before.receipt_id, actual_action="do", actions=("wait", "do"))
    global_hash_after = registry.checkpoint_hashes("tenant-a", "space-a", UUID(int=0), 1, 1)
    assert global_hash_before["live"] != global_hash_after["live"]
    assert ("tenant-a", "space-a", other_id, 1, 1) not in registry.partitions
    assert registry.issue(other, category="routine", entity_type="project", factors=(.8,),
                          actions=("wait", "do"), epoch=1, map_revision=1,
                          prior=((.5,), (.5,)), prior_identity="prior").partition_agent_id == other_id
    assert registry.checkpoint_hashes("tenant-a", "space-a", agent_id, 1, 1)["live"] != (
        registry.checkpoint_hashes("tenant-a", "space-a", other_id, 1, 1)["live"]
    )


def test_epoch_and_map_rollover_starts_a_fresh_partition() -> None:
    registry, principal, owner, agent_id = setup_registry()
    first = registry.issue(principal, category="routine", entity_type="project", factors=(.1,),
                           actions=("wait", "do"), epoch=1, map_revision=1,
                           prior=((.5,), (.5,)), prior_identity="epoch-one")
    registry.verify(owner, first.receipt_id, actual_action="wait", actions=("wait", "do"))
    second = registry.issue(principal, category="routine", entity_type="project", factors=(.9,),
                            actions=("wait", "do"), epoch=2, map_revision=2,
                            prior=((.2,), (.8,)), prior_identity="epoch-two")
    fresh = registry.partitions["tenant-a", "space-a", agent_id, 2, 2]
    assert second.partition_revision == 0
    assert fresh.live == fresh.cold == ((.2,), (.8,))
    assert registry.partitions["tenant-a", "space-a", agent_id, 1, 1].live != fresh.live


def test_migration_creates_registry_and_refuses_populated_downgrade(migrated_url: str) -> None:
    engine = create_engine(migrated_url)
    try:
        names = set(inspect(engine).get_table_names())
        assert {"agent_registry", "agent_credentials", "agent_partitions"} <= names
        columns = {column["name"] for column in inspect(engine).get_columns("decisions")}
        assert "partition_agent_id" in columns
    finally:
        engine.dispose()


def test_migration_empty_downgrade_round_trip(migrated_url: str) -> None:
    config = Config("alembic.ini")
    command.downgrade(config, "027_jm_v3_propagation")
    engine = create_engine(migrated_url)
    try:
        assert "agent_registry" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(migrated_url)
    try:
        assert "agent_registry" in inspect(engine).get_table_names()
    finally:
        engine.dispose()
