from __future__ import annotations

import asyncio
from typing import Any
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from jm_hosted.models import Reference, ScoreIn
from jm_hosted.safety.zdr import canonical_score, compute_commitment, verify_commitment
from jm_hosted.scoring.oracle import EvidenceState, TrustedEvidence
from tests.p3_helpers import tenant, space, score


def _input(value: float = 0.5) -> ScoreIn:
    return ScoreIn(reference=Reference(reference_id="case_1"), category="routine", factors={"age": value})


@pytest.mark.parametrize("value", [0.0, 0.5, 1.0])
def test_commitment_deterministic(value: float) -> None:
    data = _input(value)
    args = ("tenant-a", "space-a", "request-a", data, 1)
    assert compute_commitment(*args, tenant_secret=b"secret", factor_order=["age"]) == compute_commitment(
        *args, tenant_secret=b"secret", factor_order=["age"])


@pytest.mark.parametrize("changed", ["tenant", "space", "request", "key", "factor"])
def test_commitment_binds_scope_and_input(changed: str) -> None:
    original = compute_commitment("tenant", "space", "request", _input(), 1,
                                  tenant_secret=b"secret", factor_order=["age"])
    modified = compute_commitment(
        "other" if changed == "tenant" else "tenant", "other" if changed == "space" else "space",
        "other" if changed == "request" else "request", _input(0.6 if changed == "factor" else 0.5),
        2 if changed == "key" else 1, tenant_secret=b"secret", factor_order=["age"])
    assert original != modified


def test_verify_commitment_match_and_mismatch() -> None:
    stored = compute_commitment("tenant", "space", "key", _input(), 1,
                                tenant_secret=b"secret", factor_order=["age"])
    assert verify_commitment(stored, "tenant", "space", "key", _input(), 1,
                             tenant_secret=b"secret", factor_order=["age"])
    assert not verify_commitment(stored, "tenant", "space", "key", _input(0.7), 1,
                                 tenant_secret=b"secret", factor_order=["age"])


def test_canonical_factor_axis_enforced() -> None:
    with pytest.raises(ValueError):
        canonical_score(_input(), ["wrong"])


def test_zdr_row_has_sql_null_factors(db_client) -> None:
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    row = asyncio.run(db_client.app.state.store.decision(tid, receipt))
    assert row["factors"] is None and row["tenant_zdr"] is True
    assert len(row["request_hash"]) == 64 and row["mac_key_version"] == 1


def test_database_rejects_zdr_vector(db_client) -> None:
    from sqlalchemy import update
    from sqlalchemy.exc import DBAPIError
    from jm_hosted.db.models import decisions
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    async def corrupt() -> None:
        async with db_client.app.state.store.sessions.begin() as session:
            await session.execute(update(decisions).where(decisions.c.receipt_id == receipt)
                                  .values(factors=[0.5]))
    with pytest.raises(DBAPIError):
        asyncio.run(corrupt())
    assert asyncio.run(db_client.app.state.store.decision(tid, receipt))["factors"] is None


def test_standard_row_keeps_factors(db_client) -> None:
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid, 0.3)["receipt_id"]
    row = asyncio.run(db_client.app.state.store.decision(tid, receipt))
    assert row["factors"] == [0.3] and row["tenant_zdr"] is False


def test_zdr_compat_score_does_not_store_factors(db_client) -> None:
    import json
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    response = db_client.post("/v1/compat/systemone", headers=request_headers,
        json={"space_id": sid,
              "state": json.dumps({"reference": {"reference_id": "case_compat"},
                                   "category": "routine", "factors": {"age": 0.25}}),
              "questions": {"next": {"type": "choice", "options": ["do", "wait"]}}})
    assert response.status_code == 201, response.text
    receipt = response.json()["jm"]["receipt_id"]
    assert asyncio.run(db_client.app.state.store.decision(tid, receipt))["factors"] is None


def test_zdr_cross_tenant_denied(db_client) -> None:
    a, ha = tenant(db_client, zdr=True)
    b, hb = tenant(db_client)
    sid = space(db_client, ha)
    receipt = score(db_client, ha, sid)["receipt_id"]
    assert asyncio.run(db_client.app.state.store.decision(b, receipt)) is None
    assert db_client.get(f"/v1/spaces/{sid}/gate", headers=hb).status_code == 404


def _verify(db_client, tid: str, headers: dict[str, str], sid: str, receipt: str,
            reference_id: str, *, state: EvidenceState = "success", factors: dict[str, float] | None = None):
    now = datetime.now(timezone.utc)
    evidence_id = str(uuid4())
    db_client.app.state.evidence[(tid, UUID(receipt), evidence_id)] = TrustedEvidence(
        tenant=tid, receipt_id=UUID(receipt), reference_id=reference_id,
        evidence_id=evidence_id, observed_at=now, state=state, successful_action="do" if state == "success" else None)
    body: dict[str, Any] = {"receipt_id": receipt, "evidence_id": evidence_id, "observed_at": now.isoformat(), "executed_action": "do"}
    if factors is not None:
        body["factors"] = factors
    return db_client.post(f"/v1/spaces/{sid}/verify", headers=headers, json=body)


def test_zdr_no_label_needs_no_factors(db_client) -> None:
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    row = asyncio.run(db_client.app.state.store.decision(tid, receipt))
    response = _verify(db_client, tid, headers, sid, receipt, row["reference_id"], state="pending")
    assert response.status_code == 200 and response.json()["verdict"] == "NO_LABEL"
    assert response.json()["learned"] is False
    assert db_client.get(f"/v1/tenants/{tid}/usage", headers=headers).json()["verified"] == 0


def test_zdr_held_label_needs_no_factors(db_client) -> None:
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    row = asyncio.run(db_client.app.state.store.decision(tid, receipt))
    response = _verify(db_client, tid, headers, sid, receipt, row["reference_id"])
    assert response.status_code == 200 and response.json()["verdict"] == "CONFIRM"
    assert response.json()["learned"] is False
    assert db_client.get(f"/v1/tenants/{tid}/usage", headers=headers).json()["verified"] == 1


def test_zdr_no_label_then_mature(db_client) -> None:
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    receipt = score(db_client, headers, sid)["receipt_id"]
    row = asyncio.run(db_client.app.state.store.decision(tid, receipt))
    pending = _verify(db_client, tid, headers, sid, receipt, row["reference_id"], state="pending")
    mature = _verify(db_client, tid, headers, sid, receipt, row["reference_id"])
    assert (pending.status_code, mature.status_code) == (200, 200)
    assert pending.json()["verdict"] == "NO_LABEL" and mature.json()["verdict"] == "CONFIRM"
    assert db_client.get(f"/v1/tenants/{tid}/usage", headers=headers).json()["verified"] == 1
    second = _verify(db_client, tid, headers, sid, receipt, row["reference_id"])
    assert second.status_code == 409
    assert db_client.get(f"/v1/tenants/{tid}/usage", headers=headers).json()["verified"] == 1


def test_zdr_admitted_update_requires_matching_factors(db_client) -> None:
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    for _ in range(19):
        receipt = score(db_client, headers, sid)["receipt_id"]
        row = asyncio.run(db_client.app.state.store.decision(tid, receipt))
        response = _verify(db_client, tid, headers, sid, receipt, row["reference_id"])
        assert response.status_code == 200 and response.json()["learned"] is False
    receipt = score(db_client, headers, sid, 0.4)["receipt_id"]
    row = asyncio.run(db_client.app.state.store.decision(tid, receipt))
    mismatch = _verify(db_client, tid, headers, sid, receipt, row["reference_id"], factors={"age": 0.9})
    assert mismatch.status_code == 409
    missing = _verify(db_client, tid, headers, sid, receipt, row["reference_id"])
    assert missing.status_code == 400
    matched = _verify(db_client, tid, headers, sid, receipt, row["reference_id"], factors={"age": 0.4})
    assert matched.status_code == 200 and matched.json()["learned"] is True
    assert matched.json()["revision"] == 1
    saved = asyncio.run(db_client.app.state.store.decision(tid, receipt))
    assert saved["factors"] is None
    from fastapi.testclient import TestClient
    from jm_hosted.main import create_app
    fresh_app = create_app()
    with TestClient(fresh_app) as restarted:
        next_receipt = score(restarted, headers, sid, 0.6)["receipt_id"]
        next_row = asyncio.run(fresh_app.state.store.decision(tid, next_receipt))
        next_result = _verify(restarted, tid, headers, sid, next_receipt, next_row["reference_id"], factors={"age": 0.6})
        assert next_result.status_code == 200 and next_result.json()["revision"] == 2
        assert next_result.json()["learned"] is True


def test_checkpoint_tamper_fails_closed(db_client) -> None:
    from sqlalchemy import update
    from jm_hosted.db.models import spaces
    tid, headers = tenant(db_client, zdr=True)
    sid = space(db_client, headers)
    async def corrupt() -> None:
        store = db_client.app.state.store
        async with store.sessions.begin() as session:
            await session.execute(update(spaces).where(spaces.c.id == sid).values(checkpoint_mac="0" * 64))
    asyncio.run(corrupt())
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    response = db_client.post(f"/v1/spaces/{sid}/score", headers=request_headers,
                              json={"reference": {"reference_id": "case"}, "category": "routine", "factors": {"age": 0.5}})
    assert response.status_code == 503
