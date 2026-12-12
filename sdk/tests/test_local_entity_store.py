from __future__ import annotations

from uuid import UUID

from jm_sdk import LocalEntityStore


def test_local_entity_store_replays_issuance_after_revision_change(tmp_path) -> None:
    path = tmp_path / "pilot.sqlite"
    key = UUID("33333333-3333-4333-8333-333333333333")
    with LocalEntityStore(["review"], ["accept", "reject"], ["risk", "urgent"], path) as store:
        store.set_entity_map("customer", "review", {
            "risk": {"path": "state.days_open", "kind": "number", "minimum": 0, "maximum": 90},
            "urgent": {"path": "state.urgent", "kind": "boolean"},
        })
        entity = store.create_entity("customer", {"days_open": 45, "urgent": True})
        first = store.score_entity(entity.id, "review", {"reference_id": "case_7"}, idempotency_key=key)
        assert first.revision == 1
        updated = store.update_entity(entity.id, {"days_open": 72}, if_revision=1)
        assert updated.revision == 2
        replay = store.score_entity(entity.id, "review", {"reference_id": "case_7"}, idempotency_key=key)
        assert replay == first
        verification = store.verify(first.receipt_id, first.action)
        assert verification.verdict == "CONFIRM"

    with LocalEntityStore(["review"], ["accept", "reject"], ["risk", "urgent"], path) as reopened:
        assert reopened.get_entity(entity.id).revision == 2
        assert reopened.score_entity(entity.id, "review", {"reference_id": "case_7"}, idempotency_key=key) == first

