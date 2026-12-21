import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update

from jm_hosted.db.models import observations

from jm_hosted.main import create_app
from jm_hosted.scoring.oracle import TrustedEvidence
from tests.p2_helpers import score_case
from tests.p3_helpers import space, tenant


def _body(key: Ed25519PrivateKey, claims: dict[str, Any]) -> dict[str, Any]:
    message = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {
        **{k: claims[k] for k in ("receipt_id", "executed_action", "observed_at", "evidence_id")},
        "signed_evidence": {
            **{k: claims[k] for k in ("key_id", "state", "successful_action")},
            "signature": key.sign(message).hex(),
        },
    }


def _claims(tid: str, sid: str, receipt: dict[str, Any], reference_id: str, policy: str) -> dict[str, Any]:
    return {
        "protocol": "jm-evidence-v1", "key_id": "v1", "oracle_policy": policy,
        "tenant_id": tid, "space_id": sid, "receipt_id": receipt["receipt_id"],
        "reference_id": reference_id, "evidence_id": str(uuid4()),
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "executed_action": receipt["action"], "state": "success", "successful_action": receipt["action"],
    }


def test_production_verifies_without_fixtures_across_restart(
    db_client: TestClient, migrated_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    tid, headers = tenant(db_client, zdr=True)
    other, foreign_headers = tenant(db_client)
    created = db_client.post("/v1/spaces", headers=headers,
        json={"name": "schedule", "categories": ["routine"], "actions": ["do", "wait"],
              "factors": ["age"], "oracle_policy": "fixture", "evidence_policy": "attested_only"})
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    receipt = score_case(db_client, sid, headers, {
        "reference": {"reference_id": "case_abc"}, "category": "routine", "factors": {"age": 0.5},
    })
    key = Ed25519PrivateKey.generate()
    foreign_key = Ed25519PrivateKey.generate()
    claims = _claims(tid, sid, receipt, "case_abc", "fixture")
    body = _body(key, claims)
    instant = datetime.fromisoformat(claims["observed_at"])
    body["observed_at"] = instant.astimezone(timezone(timedelta(hours=5, minutes=30))).isoformat()
    path = f"/v1/spaces/{sid}/verify"
    registry = {t: {"fixture": {"v1": k.public_key().public_bytes_raw().hex()}}
                for t, k in [(tid, key), (other, foreign_key)]}
    monkeypatch.setenv("JM_ENV", "production")
    monkeypatch.delenv("JM_EVIDENCE_PUBLIC_KEYS", raising=False)
    with TestClient(create_app()) as api:
        assert api.post(path, headers=headers, json=body).status_code == 503
        monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps(registry))
        assert api.post(path, headers=foreign_headers, json=body).status_code == 404
        assert api.post(path, headers=headers, json=_body(foreign_key, claims)).status_code == 422
        # Even a matching process-local fixture cannot authorize production requests.
        rid = UUID(receipt["receipt_id"])
        cast(FastAPI, api.app).state.evidence[(tid, rid, claims["evidence_id"])] = TrustedEvidence(
            tid, rid, "case_abc", claims["evidence_id"], datetime.fromisoformat(claims["observed_at"]),
            "success", receipt["action"])
        unsigned = {k: v for k, v in body.items() if k != "signed_evidence"}
        assert api.post(path, headers=headers, json=unsigned).status_code == 422
        assert api.get("/v1/usage", headers=headers).json()["verified"] == 0
        pending = _body(key, {**claims, "evidence_id": "early", "state": "pending", "successful_action": None})
        assert api.post(path, headers=headers, json=pending).json()["verdict"] == "NO_LABEL"
        assert api.get("/v1/usage", headers=headers).json()["verified"] == 0
    with TestClient(create_app()) as api:
        recorded = api.post(path, headers=headers, json=body)
        assert recorded.status_code == 200, recorded.text
        assert recorded.json()["verdict"] == "CONFIRM"
        # Pre-normalization builds stored the caller offset and the attested UTC instant.
        historical = {"request": {k: v for k, v in body.items() if k != "signed_evidence"},
                      "evidence_source": "attested", "evidence": {
                          "tenant": tid, "receipt_id": receipt["receipt_id"], "reference_id": "case_abc",
                          "evidence_id": claims["evidence_id"], "observed_at": instant.isoformat(),
                          "state": "success", "successful_action": receipt["action"]}}
        old_digest = hashlib.sha256(json.dumps(historical, sort_keys=True).encode()).hexdigest()

        db = create_engine(migrated_url)
        try:
            with db.begin() as conn:
                conn.execute(update(observations).where(observations.c.receipt_id == receipt["receipt_id"],
                    observations.c.evidence_id == claims["evidence_id"]).values(evidence_hash=old_digest))
        finally:
            db.dispose()
    with TestClient(create_app()) as api:
        replay = api.post(path, headers=headers, json=body)
        assert replay.status_code == 200 and replay.json() == recorded.json()
        changed = _body(key, {**claims, "state": "review", "successful_action": None})
        assert api.post(path, headers=headers, json=changed).status_code == 409
        assert api.get("/v1/usage", headers=headers).json()["verified"] == 1


def test_signature_binds_request_and_stored_context(
    client: TestClient, headers: dict[str, str], created_space: str,
    sample_score_input: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = Ed25519PrivateKey.generate()
    encoded = key.public_key().public_bytes_raw().hex()
    policy = "show_rate_v1"
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps({"tenant-a": {policy: {"v1": encoded, "v2": encoded}}}))
    receipt = score_case(client, created_space, headers, sample_score_input)
    claims = _claims("tenant-a", created_space, receipt, sample_score_input["reference"]["reference_id"], policy)
    body = _body(key, claims)
    path = f"/v1/spaces/{created_space}/verify"
    for field in ("protocol", "tenant_id", "space_id", "receipt_id", "reference_id", "oracle_policy",
                  "evidence_id", "key_id", "observed_at", "executed_action", "state", "successful_action"):
        wrong = _body(key, {**claims, field: "different"})
        modified = {**body, "signed_evidence": {**body["signed_evidence"], "signature": wrong["signed_evidence"]["signature"]}}
        response = client.post(path, headers=headers, json=modified)
        assert response.status_code == 422, field
    invalid_cases: tuple[dict[str, Any], ...] = ({"key_id": "unknown"}, {"state": "success", "successful_action": None},
                    {"state": "pending"}, {"successful_action": "other"},
                        # The shared future guard allows a full 24 hours for clock skew.
                        {"observed_at": (datetime.now(timezone.utc) + timedelta(hours=25)).isoformat(timespec="microseconds")})
    for changes in invalid_cases:
        assert client.post(path, headers=headers, json=_body(key, {**claims, **changes})).status_code == 422
    assert client.post(path, headers=headers, json=body).json()["verdict"] == "CONFIRM"


def test_sandbox_fixture_and_invalid_signature(db_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    receipt = score_case(db_client, sid, headers, {
        "reference": {"reference_id": "case_xyz"}, "category": "routine", "factors": {"age": 0.5},
    })
    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("JM_ENV", "sandbox")
    monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps({
        tid: {"fixture": {"v1": key.public_key().public_bytes_raw().hex()}}}))
    claims = _claims(tid, sid, receipt, "case_xyz", "fixture")
    body = _body(Ed25519PrivateKey.generate(), claims)
    unsigned = {k: v for k, v in body.items() if k != "signed_evidence"}
    path = f"/v1/spaces/{sid}/verify"
    with TestClient(create_app()) as api:
        rid = UUID(receipt["receipt_id"])
        cast(FastAPI, api.app).state.evidence[(tid, rid, claims["evidence_id"])] = TrustedEvidence(
            tid, rid, "case_xyz", claims["evidence_id"], datetime.fromisoformat(claims["observed_at"]),
            "success", receipt["action"])
        assert api.post(path, headers=headers, json=body).status_code == 422
        assert api.post(path, headers=headers, json=unsigned).json()["verdict"] == "CONFIRM"


def test_pilot_verifies_against_operator_file(
    db_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    tid, headers = tenant(db_client)
    other, foreign_headers = tenant(db_client)
    sid = space(db_client, headers)
    receipt = score_case(db_client, sid, headers, {
        "reference": {"reference_id": "pilot_case"}, "category": "routine", "factors": {"age": 0.5},
    })
    path = f"/v1/spaces/{sid}/verify"
    action = "wait" if receipt["action"] == "do" else "do"
    body = {"receipt_id": receipt["receipt_id"], "evidence_id": "snapshot_1", "executed_action": action,
            "observed_at": datetime.now(timezone.utc).isoformat()}
    record = {**body, "tenant_id": tid, "space_id": sid, "reference_id": "pilot_case",
              "oracle_policy": "fixture", "state": "review", "successful_action": None}
    fixture = tmp_path / "snapshots.json"
    monkeypatch.setenv("JM_ENV", "sandbox")
    monkeypatch.setenv("JM_SANDBOX_EVIDENCE_FILE", str(fixture))
    with TestClient(create_app()) as api:
        assert api.post(path, headers=headers, json=body).status_code == 503
        fixture.write_text("{broken", encoding="utf-8")
        assert api.post(path, headers=headers, json=body).status_code == 503
        # Each entry has exactly one wrong binding. No entry authorizes the request.
        foreign_records = [{**record, field: value} for field, value in (
            ("tenant_id", other), ("space_id", str(uuid4())), ("receipt_id", str(uuid4())),
            ("reference_id", "other_case"), ("oracle_policy", "other"), ("evidence_id", "other"))]
        fixture.write_text(json.dumps(foreign_records), encoding="utf-8")
        assert api.post(path, headers=headers, json=body).status_code == 404
        fixture.write_text(json.dumps([record, record]), encoding="utf-8")
        assert api.post(path, headers=headers, json=body).status_code == 503
        fixture.write_text(json.dumps([{**record, "state": "success"}]), encoding="utf-8")
        assert api.post(path, headers=headers, json=body).status_code == 503
        fixture.write_text(json.dumps([record]), encoding="utf-8")
        assert api.post(path, headers=foreign_headers, json=body).status_code == 404
        for changed in ({"executed_action": receipt["action"]},
                        {"observed_at": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()},
                        {"state": "success"}):
            assert api.post(path, headers=headers, json={**body, **changed}).status_code == 422
        assert api.post(path, headers=headers, json=body).json()["verdict"] == "NO_LABEL"
        final_body = {**body, "evidence_id": "snapshot_2", "observed_at": datetime.now(timezone.utc).isoformat()}
        final_record = {**record, **final_body, "state": "success", "successful_action": action}
        fixture.write_text(json.dumps([record, final_record]), encoding="utf-8")
        recorded = api.post(path, headers=headers, json=final_body)
        assert recorded.status_code == 200 and recorded.json()["verdict"] == "OVERRIDE"
    with TestClient(create_app()) as api:
        replay = api.post(path, headers=headers, json=final_body)
        assert replay.status_code == 200 and replay.json() == recorded.json()
        assert api.get("/v1/usage", headers=headers).json()["verified"] == 1
    monkeypatch.setenv("JM_ENV", "production")
    with TestClient(create_app()) as api:
        replay = api.post(path, headers=headers, json=final_body)
        assert replay.status_code == 200 and replay.json() == recorded.json()
