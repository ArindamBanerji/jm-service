"""Per-space evidence requirements and durable provenance."""
from __future__ import annotations

import json
import secrets
import string
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from jm_hosted.db.models import observations, spaces
from tests.p3_helpers import tenant


def _space(client: TestClient, headers: dict[str, str], policy: str | None = None) -> str:
    body = {"name": "schedule", "categories": ["routine"], "actions": ["do", "wait"],
            "factors": ["age"], "oracle_policy": "fixture"}
    if policy is not None:
        body["evidence_policy"] = policy
    response = client.post("/v1/spaces", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _score(client: TestClient, headers: dict[str, str], space_id: str) -> tuple[dict, str]:
    reference_id = "case_" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(16))
    response = client.post(f"/v1/spaces/{space_id}/score",
                           headers={**headers, "Idempotency-Key": str(uuid4())},
                           json={"reference": {"reference_id": reference_id}, "category": "routine",
                                 "factors": {"age": 0.5}})
    assert response.status_code == 201, response.text
    return response.json(), reference_id


def _reported(receipt: dict, *, evidence_id: str | None = None,
              observed_at: datetime | None = None) -> dict:
    return {"receipt_id": receipt["receipt_id"], "evidence_id": evidence_id or uuid4().hex,
            "observed_at": (observed_at or datetime.now(timezone.utc)).isoformat(),
            "executed_action": receipt["action"]}


def _attested(body: dict, tenant_id: str, space_id: str, reference_id: str,
              key: Ed25519PrivateKey) -> dict:
    observed = datetime.fromisoformat(body["observed_at"]).astimezone(timezone.utc)
    claims = {"protocol": "jm-evidence-v1", "key_id": "v1", "tenant_id": tenant_id,
              "space_id": space_id, "receipt_id": body["receipt_id"],
              "reference_id": reference_id, "oracle_policy": "fixture",
              "evidence_id": body["evidence_id"],
              "observed_at": observed.isoformat(timespec="microseconds"),
              "executed_action": body["executed_action"], "state": "success",
              "successful_action": body["executed_action"]}
    message = json.dumps(claims, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
    return {**body, "signed_evidence": {"key_id": "v1", "state": "success",
            "successful_action": body["executed_action"], "signature": key.sign(message).hex()}}


def _register_key(monkeypatch: pytest.MonkeyPatch, tenant_id: str) -> Ed25519PrivateKey:
    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps({tenant_id: {"fixture": {
        "v1": key.public_key().public_bytes_raw().hex()}}}))
    return key


def test_default_reported_accepts_unsigned_and_records_source(
    db_client: TestClient, migrated_url: str,
) -> None:
    tenant_id, headers = tenant(db_client)
    sid = _space(db_client, headers)
    receipt, _ = _score(db_client, headers, sid)
    response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                              json=_reported(receipt))
    assert response.status_code == 200, response.text
    assert response.json()["verdict"] == "CONFIRM"
    assert response.json()["evidence_source"] == "reported"
    assert response.json()["gate"]["reported_count"] == 1
    engine = create_engine(migrated_url)
    with engine.connect() as conn:
        assert conn.execute(select(spaces.c.evidence_policy).where(spaces.c.id == sid)).scalar_one() == "reported"
        assert conn.execute(select(observations.c.evidence_source).where(
            observations.c.receipt_id == receipt["receipt_id"])).scalar_one() == "reported"
    engine.dispose()


def test_reported_space_accepts_valid_signature(
    db_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id, headers = tenant(db_client)
    sid = _space(db_client, headers, "reported")
    receipt, reference_id = _score(db_client, headers, sid)
    key = _register_key(monkeypatch, tenant_id)
    body = _attested(_reported(receipt), tenant_id, sid, reference_id, key)
    response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["evidence_source"] == "attested"


def test_attested_only_rejects_unsigned(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    sid = _space(db_client, headers, "attested_only")
    receipt, _ = _score(db_client, headers, sid)
    response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                              json=_reported(receipt))
    assert response.status_code == 422
    assert response.json()["detail"] == "Signed evidence required"
    assert db_client.get(f"/v1/spaces/{sid}/gate", headers=headers).json()["categories"][0][
        "evidence_basis"] == "attested"


def test_attested_only_accepts_valid_signature(
    db_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id, headers = tenant(db_client)
    sid = _space(db_client, headers, "attested_only")
    receipt, reference_id = _score(db_client, headers, sid)
    key = _register_key(monkeypatch, tenant_id)
    response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                              json=_attested(_reported(receipt), tenant_id, sid, reference_id, key))
    assert response.status_code == 200, response.text
    assert response.json()["evidence_source"] == "attested"


def test_gate_counts_mixed_sources(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_id, headers = tenant(db_client)
    sid = _space(db_client, headers)
    first, _ = _score(db_client, headers, sid)
    assert db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                          json=_reported(first)).status_code == 200
    second, reference_id = _score(db_client, headers, sid)
    key = _register_key(monkeypatch, tenant_id)
    response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                              json=_attested(_reported(second), tenant_id, sid, reference_id, key))
    assert response.status_code == 200, response.text
    gate = db_client.get(f"/v1/spaces/{sid}/gate", headers=headers).json()["categories"][0]
    assert gate["evidence_basis"] == "mixed"
    assert gate["reported_count"] == gate["attested_count"] == 1
    assert gate["verified"] == 2


def test_default_policy_is_reported(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    sid = _space(db_client, headers)
    spaces_response = db_client.get("/v1/spaces", headers=headers)
    assert spaces_response.status_code == 200
    item = next(item for item in spaces_response.json()["items"] if item["id"] == sid)
    assert item["evidence_policy"] == item["config"]["evidence_policy"] == "reported"


def test_invalid_evidence_policy_is_422(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    response = db_client.post("/v1/spaces", headers=headers,
                              json={"name": "schedule", "categories": ["routine"],
                                    "actions": ["do", "wait"], "factors": ["age"],
                                    "oracle_policy": "fixture", "evidence_policy": "none"})
    assert response.status_code == 422


def test_reported_labels_open_gate_and_learn(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    sid = _space(db_client, headers)
    final: dict = {}
    for _ in range(20):
        receipt, _ = _score(db_client, headers, sid)
        response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                                  json=_reported(receipt))
        assert response.status_code == 200, response.text
        final = response.json()
    assert final["gate"]["status"] == "OPEN"
    assert final["gate"]["reported_count"] == 20
    assert final["learned"] is True and final["revision"] == 1


def test_source_change_on_same_evidence_id_conflicts(
    db_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id, headers = tenant(db_client)
    sid = _space(db_client, headers)
    receipt, reference_id = _score(db_client, headers, sid)
    body = _reported(receipt)
    first = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers, json=body)
    assert first.status_code == 200
    key = _register_key(monkeypatch, tenant_id)
    changed = _attested(body, tenant_id, sid, reference_id, key)
    assert db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                          json=changed).status_code == 409
    replay = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers, json=body)
    assert replay.status_code == 200 and replay.json() == first.json()


def test_future_observation_rejected(db_client: TestClient) -> None:
    _, headers = tenant(db_client)
    sid = _space(db_client, headers)
    receipt, _ = _score(db_client, headers, sid)
    response = db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                              json=_reported(receipt, observed_at=datetime.now(timezone.utc) + timedelta(days=2)))
    assert response.status_code == 422


def test_migration_backfills_legacy_observation_response(
    db_client: TestClient, migrated_url: str,
) -> None:
    _, headers = tenant(db_client)
    sid = _space(db_client, headers)
    receipt, _ = _score(db_client, headers, sid)
    assert db_client.post(f"/v1/spaces/{sid}/verify", headers=headers,
                          json=_reported(receipt)).status_code == 200
    config = Config("alembic.ini")
    command.downgrade(config, "011_c6_plans")
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE observations SET response = json_remove(response, "
                             "'$.evidence_source', '$.gate.evidence_basis', "
                             "'$.gate.reported_count', '$.gate.attested_count')")
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(migrated_url)
    with engine.connect() as conn:
        row = conn.execute(select(observations.c.evidence_source, observations.c.response)
                           .where(observations.c.receipt_id == receipt["receipt_id"])).one()
    engine.dispose()
    assert row.evidence_source == row.response["evidence_source"] == "attested"
    assert row.response["gate"]["attested_count"] == row.response["gate"]["verified"] == 1
