from __future__ import annotations

from typing import Any, cast
from uuid import UUID, uuid4

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select

import pytest
from jm_hosted.db.models import billing_accounts
from jm_hosted.db.models import graduation_ledger, spaces
from jm_hosted.scoring.transfer import transfer_history
from tests.p3_helpers import tenant


pytestmark = pytest.mark.usefixtures("paid_memory_tenants")


BASE = {"categories": ["routine"], "actions": ["accept", "reject"], "factors": ["age"],
        "oracle_policy": "fixture"}


@pytest.fixture(autouse=True)
def allow_multiple_in_memory_spaces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)


def _state(client: TestClient) -> Any:
    return cast(Any, client.app).state


def _space(client: TestClient, headers: dict[str, str], name: str, **overrides: object) -> str:
    bound = "effective_until" if name in {"donor", "source"} else "effective_from"
    body = {**BASE, "name": name, bound: "2027-01-01", **overrides}
    response = client.post("/v1/spaces", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _score(client: TestClient, headers: dict[str, str], space_id: str, reference: str = "case") -> dict:
    response = client.post(f"/v1/spaces/{space_id}/score",
                           headers={**headers, "Idempotency-Key": str(uuid4())},
                           json={"reference": {"reference_id": reference}, "category": "routine",
                                 "factors": {"age": .4}})
    assert response.status_code == 201, response.text
    return response.json()


def _seed_donor(client: TestClient, headers: dict[str, str]) -> tuple[str, np.ndarray]:
    donor = _space(client, headers, "donor")
    _score(client, headers, donor)
    scorer = _state(client).scorers["tenant-a", UUID(donor)]
    scorer.mu[:] = np.asarray([[[.91], [.17]]])
    return donor, scorer.mu.copy()


def test_compatible_spaces_validate(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "donor")
    recipient = _space(client, headers, "recipient")
    response = client.post(f"/v1/spaces/{recipient}/transfer/validate", headers=headers,
                           json={"donor_space_id": donor})
    assert response.status_code == 200 and response.json()["compatible"] is True


def test_category_count_mismatch_fails_validation(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "donor", categories=["routine", "urgent"])
    recipient = _space(client, headers, "recipient")
    response = client.post(f"/v1/spaces/{recipient}/transfer/validate", headers=headers,
                           json={"donor_space_id": donor})
    assert response.status_code == 200
    assert response.json()["compatible"] is False
    assert any("category count" in reason for reason in response.json()["reasons"])


def test_apply_transfer_copies_centroids(client: TestClient, headers: dict[str, str]) -> None:
    donor, expected = _seed_donor(client, headers)
    recipient = _space(client, headers, "recipient")
    response = client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                           json={"donor_space_id": donor})
    assert response.status_code == 200 and response.json()["applied"] is True
    actual = _state(client).scorers["tenant-a", UUID(recipient)].mu
    assert np.array_equal(actual, expected)


def test_recipient_counters_reset_to_zero(client: TestClient, headers: dict[str, str]) -> None:
    donor, _ = _seed_donor(client, headers)
    recipient = _space(client, headers, "recipient")
    assert client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                       json={"donor_space_id": donor}).status_code == 200
    scorer = _state(client).scorers["tenant-a", UUID(recipient)]
    assert scorer.decision_count == 0 and int(scorer.counts.sum()) == 0
    assert sum(scorer._verified_count.values()) == 0


def test_recipient_gate_starts_closed(client: TestClient, headers: dict[str, str]) -> None:
    donor, _ = _seed_donor(client, headers)
    recipient = _space(client, headers, "recipient")
    assert client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                       json={"donor_space_id": donor}).status_code == 200
    gate = client.get(f"/v1/spaces/{recipient}/gate", headers=headers)
    assert gate.status_code == 200 and gate.json()["categories"][0]["status"] == "CLOSED"


def test_donor_is_unchanged(client: TestClient, headers: dict[str, str]) -> None:
    donor, expected = _seed_donor(client, headers)
    recipient = _space(client, headers, "recipient")
    client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                json={"donor_space_id": donor})
    assert np.array_equal(_state(client).scorers["tenant-a", UUID(donor)].mu, expected)


def test_transfer_is_logged_in_graduation_ledger(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "donor")
    recipient = _space(client, headers, "recipient")
    response = client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                           json={"donor_space_id": donor})
    assert response.status_code == 200
    records = _state(client).graduation_ledgers["tenant-a", UUID(recipient)].records
    assert records and all(record.trigger == "transfer_applied" for record in records)


def test_revert_within_fifty_decisions_restores_cold_state(client: TestClient, headers: dict[str, str]) -> None:
    donor, _ = _seed_donor(client, headers)
    recipient = _space(client, headers, "recipient")
    assert client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                       json={"donor_space_id": donor}).status_code == 200
    response = client.post(f"/v1/spaces/{recipient}/transfer/revert", headers=headers, json={})
    assert response.status_code == 200 and response.json() == {"reverted": True, "decisions_since_transfer": 0}
    assert ("tenant-a", UUID(recipient)) not in _state(client).scorers


def test_revert_after_fifty_decisions_is_rejected(client: TestClient, headers: dict[str, str]) -> None:
    donor, _ = _seed_donor(client, headers)
    recipient = _space(client, headers, "recipient")
    assert client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                       json={"donor_space_id": donor}).status_code == 200
    for index in range(51):
        _score(client, headers, recipient, f"case-{index}")
    response = client.post(f"/v1/spaces/{recipient}/transfer/revert", headers=headers, json={})
    assert response.status_code == 409


def test_nonempty_recipient_requires_confirmation(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "donor")
    recipient = _space(client, headers, "recipient")
    _score(client, headers, recipient)
    response = client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                           json={"donor_space_id": donor})
    assert response.status_code == 409


def test_action_mapping_remaps_centroid_axes(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "donor", actions=["yes", "no"])
    _score(client, headers, donor)
    _state(client).scorers["tenant-a", UUID(donor)].mu[:] = np.asarray([[[.81], [.19]]])
    recipient = _space(client, headers, "recipient", actions=["approve", "decline"])
    response = client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers, json={
        "donor_space_id": donor, "mapping": {"actions": {"yes": "approve", "no": "decline"}}})
    assert response.status_code == 200
    assert np.array_equal(_state(client).scorers["tenant-a", UUID(recipient)].mu,
                          np.asarray([[[.81], [.19]]]))


def test_history_contains_provenance(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "donor")
    recipient = _space(client, headers, "recipient")
    client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                json={"donor_space_id": donor})
    history = client.get(f"/v1/spaces/{recipient}/transfer/history", headers=headers).json()
    assert history["count"] == 1
    assert history["items"][0]["donor_space_id"] == donor
    assert {"pre_state", "package"}.isdisjoint(history["items"][0])


def test_tenant_isolation_blocks_cross_tenant_transfer(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "donor")
    other_headers = {"X-API-Key": "demo-owner-b", "Idempotency-Key": str(uuid4())}
    recipient = _space(client, other_headers, "recipient")
    response = client.post(f"/v1/spaces/{recipient}/transfer/validate", headers=other_headers,
                           json={"donor_space_id": donor})
    assert response.status_code == 404


def test_db_transfer_persists_history_and_ledger(db_client: TestClient, migrated_url: str) -> None:
    owner, headers = tenant(db_client)
    with create_engine(migrated_url).begin() as connection:
        connection.execute(billing_accounts.update().where(billing_accounts.c.tenant_id == owner).values(
            pending_plan="pro", effective_at=func.now()))
    donor = _space(db_client, headers, "donor")
    recipient = _space(db_client, headers, "recipient")
    response = db_client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                              json={"donor_space_id": donor})
    assert response.status_code == 200, response.text
    with create_engine(migrated_url).connect() as connection:
        history = connection.execute(select(transfer_history.c.donor_space_id).where(
            transfer_history.c.tenant_id == owner, transfer_history.c.recipient_space_id == recipient)).scalar_one()
        trigger = connection.execute(select(graduation_ledger.c.trigger).where(
            graduation_ledger.c.tenant_id == owner, graduation_ledger.c.space_id == recipient)).scalar_one()
    assert history == donor and trigger == "transfer_applied"
    summary = db_client.get(f"/v1/spaces/{recipient}/graduation/summary", headers=headers)
    assert summary.status_code == 200 and summary.json()["items"][0]["current_level"] == "SHADOW"
    restored = db_client.post(f"/v1/spaces/{recipient}/transfer/revert", headers=headers)
    assert restored.status_code == 200 and restored.json()["decisions_since_transfer"] == 0
    from alembic import command
    from alembic.config import Config
    # Exercise revision 034's guard with the same undated rows an older installation has.
    with create_engine(migrated_url).begin() as connection:
        connection.execute(spaces.update().values(effective_from=None, effective_until=None))
    with pytest.raises(RuntimeError, match="transfer_history"):
        command.downgrade(Config("alembic.ini"), "033_judgment_capital_graduation")
    with create_engine(migrated_url).connect() as connection:
        assert connection.scalar(select(func.count()).select_from(transfer_history)) == 1


def test_overwrite_requires_fresh_recipient_evidence(client: TestClient, headers: dict[str, str]) -> None:
    donor = _space(client, headers, "source")
    recipient = _space(client, headers, "target")
    state = _state(client)
    for index in range(20):
        score = _score(client, headers, recipient, f"r-{index}")
        state.finals[UUID(score["receipt_id"])] = "CONFIRM"
    assert client.get(f"/v1/spaces/{recipient}/gate", headers=headers).json()["categories"][0]["status"] == "OPEN"
    applied = client.post(f"/v1/spaces/{recipient}/transfer/apply", headers=headers,
                          json={"donor_space_id": donor, "confirm_overwrite": True})
    assert applied.status_code == 200
    gate = client.get(f"/v1/spaces/{recipient}/gate", headers=headers).json()["categories"][0]
    assert gate["verified"] == 0 and gate["status"] == "CLOSED"
    assert _score(client, headers, recipient)["tier"] == "SHADOW"
