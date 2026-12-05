"""Trusted outcome fixtures for the in-memory P2 tests."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from fastapi import FastAPI
from typing import cast
from jm_hosted.scoring.oracle import EvidenceState, TrustedEvidence


def score_case(client: TestClient, space_id: str, headers: dict, payload: dict) -> dict:
    request_headers = {**headers, "Idempotency-Key": str(uuid4())}
    response = client.post(f"/v1/spaces/{space_id}/score", headers=request_headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def verify_case(client: TestClient, space_id: str, headers: dict, payload: dict,
                score: dict, *, state: EvidenceState = "success", action: str | None = None,
                evidence_id: str | None = None, observed_at: datetime | None = None) -> tuple[dict, dict]:
    evidence_id = evidence_id or "e_" + uuid4().hex
    observed_at = observed_at or datetime.now(timezone.utc)
    chosen = action or score["action"]
    evidence = TrustedEvidence(tenant="tenant-a", receipt_id=UUID(score["receipt_id"]),
        reference_id=payload["reference"]["reference_id"],
        evidence_id=evidence_id, observed_at=observed_at, state=state,
        successful_action=chosen if state == "success" else None)
    cast(FastAPI, client.app).state.evidence[("tenant-a", evidence.receipt_id, evidence_id)] = evidence
    body = {"receipt_id": score["receipt_id"], "evidence_id": evidence_id,
            "observed_at": observed_at.isoformat(), "executed_action": chosen}
    return body, client.post(f"/v1/spaces/{space_id}/verify", headers=headers, json=body).json()
