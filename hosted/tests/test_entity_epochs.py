"""JM-V2-07 epoch CAS, reset, and checkpoint proof groups."""
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from jm_hosted.scoring.epochs import (EpochCASConflict, EpochRegistry, checkpoint_mac,
                                      geometry_hash, verify_checkpoint)


def _registry() -> tuple[EpochRegistry, str, UUID]:
    return EpochRegistry(), "tenant-a", uuid4()


def test_cas_activation_resets_runtime_and_supports_warm_start() -> None:
    registry, tenant, space = _registry()
    first = registry.create(tenant_id=tenant, space_id=space, categories=["c"], actions=["a", "b"],
                            factors=["f"], expressions={"f": {"type": "identity", "field": "f"}}, prior=[.2])
    registry.activate(tenant, space, first.epoch, expected_epoch=None)
    second = registry.create(tenant_id=tenant, space_id=space, categories=["c"], actions=["a", "b"],
                             factors=["f"], expressions={"f": {"type": "identity", "field": "f"}}, prior=[.3])
    reset = registry.activate(tenant, space, second.epoch, expected_epoch=first.epoch, warm_start=[.8])
    assert reset.centroids == [.8] and reset.gate_counters == {}
    with pytest.raises(EpochCASConflict):
        registry.activate(tenant, space, first.epoch, expected_epoch=first.epoch)


def test_geometry_bound_checkpoint_rejects_tampering() -> None:
    geometry = geometry_hash(categories=["c"], actions=["a", "b"], factors=["f"], expressions={}, prior=[.5])
    state = {"centroids": [.5], "gate_counters": {}}
    mac = checkpoint_mac(state, tenant_id="t", space_id="s", epoch=2, geometry=geometry, secret=b"secret")
    verify_checkpoint(state, mac, tenant_id="t", space_id="s", epoch=2, geometry=geometry, secret=b"secret")
    with pytest.raises(ValueError):
        verify_checkpoint(state, mac, tenant_id="t", space_id="s", epoch=3, geometry=geometry, secret=b"secret")


def test_old_receipt_can_finalize_but_cannot_train_new_epoch() -> None:
    registry, tenant, space = _registry()
    first = registry.create(tenant_id=tenant, space_id=space, categories=["c"], actions=["a", "b"],
                            factors=["f"], expressions={}, prior=[.5])
    registry.activate(tenant, space, first.epoch, expected_epoch=None)
    second = registry.create(tenant_id=tenant, space_id=space, categories=["c"], actions=["a", "b"],
                             factors=["f"], expressions={}, prior=[.5])
    registry.activate(tenant, space, second.epoch, expected_epoch=first.epoch)
    assert not registry.may_train(receipt_epoch=first.epoch, active_epoch=second.epoch)


def test_epoch_api_persists_definition_and_enforces_cas(client: TestClient, headers: dict[str, str],
                                                        created_space: str) -> None:
    body = {"categories": ["routine"], "actions": ["allow", "deny"], "factors": ["f"],
            "expressions": {"f": {"type": "identity", "field": "f"}}, "prior": [0.5]}
    created = client.post(f"/v1/spaces/{created_space}/epochs", headers=headers, json=body)
    assert created.status_code == 201, created.text
    epoch = created.json()
    activated = client.post(f"/v1/spaces/{created_space}/epochs/{epoch['id']}/activate",
                            headers=headers, json={"expected_epoch": None})
    assert activated.status_code == 200 and activated.json()["state"] == "active"
    stale = client.post(f"/v1/spaces/{created_space}/epochs/{epoch['id']}/activate",
                        headers=headers, json={"expected_epoch": None})
    assert stale.status_code == 409
