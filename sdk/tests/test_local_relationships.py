from pathlib import Path
from jm_sdk.local import LocalEntityStore


def test_reopen_after_unlink_and_purge_neighbor(tmp_path: Path) -> None:
    def reopen() -> LocalEntityStore:
        return LocalEntityStore(["visit"], ["stay", "leave"], ["level"], state_path=tmp_path / "intake.db")
    store = reopen()
    subject = store.create_entity("project", {})
    peer = store.create_entity("system", {"level": 4})
    edge = store.create_entity_link(subject.id, peer.id, "intake")
    store.set_entity_map("project", "visit", {"level": {"kind": "number", "minimum": 0, "maximum": 5,
        "path": "state.level", "linked_entity": {"direction": "out", "relationship": "intake"}}})
    issued = store.score_entity(subject.id, "visit", {"reference_id": "visit"})
    assert store._score_factors[str(issued.receipt_id)] == [0.8]
    store.delete_entity_link(edge)
    restored = reopen()
    restored.delete_entity(peer.id)
    assert str(issued.receipt_id) not in reopen()._scores
