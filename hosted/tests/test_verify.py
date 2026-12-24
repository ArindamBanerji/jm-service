from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from typing import cast
from jm_hosted.scoring.oracle import TrustedEvidence
from tests.ops_helpers import set_plan
from tests.p2_helpers import score_case, verify_case


def test_confirm_is_held_before_calibration(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    _, result = verify_case(client, created_space, headers, sample_score_input, score)
    assert result["verdict"] == "CONFIRM" and result["learned"] is False and result["revision"] == 0


def test_override_requires_trusted_success(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    alternate = next(a for a in cast(FastAPI, client.app).state.spaces[("tenant-a", __import__("uuid").UUID(created_space))].config.actions if a != score["action"])
    _, result = verify_case(client, created_space, headers, sample_score_input, score, action=alternate)
    assert result["verdict"] == "OVERRIDE" and result["resolved_action"] == alternate and not result["learned"]


def test_unverified_success_is_rejected(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    observed = datetime.now(timezone.utc)
    alternate = "refer" if score["action"] != "refer" else "waitlist"
    receipt = __import__("uuid").UUID(score["receipt_id"])
    cast(FastAPI, client.app).state.evidence[("tenant-a", receipt, "mismatch")] = TrustedEvidence(
        "tenant-a", receipt, sample_score_input["reference"]["reference_id"], "mismatch", observed,
        "success", alternate)
    body = {"receipt_id": score["receipt_id"], "evidence_id": "mismatch",
            "observed_at": observed.isoformat(), "executed_action": score["action"]}
    response = client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json=body)
    assert response.status_code == 422 and len(cast(FastAPI, client.app).state.finals) == 0


def test_no_label_does_not_advance_revision(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    _, result = verify_case(client, created_space, headers, sample_score_input, score, state="pending")
    assert result["verdict"] == "NO_LABEL" and result["resolved_action"] is None and result["revision"] == 0


def test_no_label_then_mature(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    _, first = verify_case(client, created_space, headers, sample_score_input, score, state="review")
    _, second = verify_case(client, created_space, headers, sample_score_input, score)
    assert first["verdict"] == "NO_LABEL" and second["verdict"] == "CONFIRM"


@pytest.mark.parametrize("final", ["CONFIRM", "OVERRIDE"])
def test_second_final_conflicts(client: TestClient, headers: dict, created_space: str, sample_score_input: dict, final: str) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    alternate = "refer" if score["action"] != "refer" else "waitlist"
    _, first = verify_case(client, created_space, headers, sample_score_input, score,
                           action=score["action"] if final == "CONFIRM" else alternate)
    assert first["verdict"] == final
    body, _ = verify_case(client, created_space, headers, sample_score_input, score)
    response = client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json=body)
    assert response.status_code == 409


def test_identical_evidence_replays(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    body, first = verify_case(client, created_space, headers, sample_score_input, score)
    second = client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json=body)
    assert second.status_code == 200 and second.json() == first


def test_evidence_change_conflicts(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    body, _ = verify_case(client, created_space, headers, sample_score_input, score)
    key = ("tenant-a", __import__("uuid").UUID(score["receipt_id"]), body["evidence_id"])
    old = cast(FastAPI, client.app).state.evidence[key]
    cast(FastAPI, client.app).state.evidence[key] = TrustedEvidence(old.tenant, old.receipt_id, old.reference_id, old.evidence_id, old.observed_at, "review")
    assert client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json=body).status_code == 409


def test_before_score_time_rejected(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    observed = datetime.now(timezone.utc) - timedelta(days=1)
    body, _ = verify_case(client, created_space, headers, sample_score_input, score, observed_at=observed)
    assert client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json=body).status_code == 422


def test_future_time_rejected(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    # The shared future guard allows a full 24 hours for clock skew.
    body, _ = verify_case(client, created_space, headers, sample_score_input, score,
                          observed_at=datetime.now(timezone.utc) + timedelta(hours=25))
    assert client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json=body).status_code == 422


def test_wrong_space_receipt_hidden(db_client: TestClient, migrated_url: str,
                                    sample_space_config: dict, sample_score_input: dict) -> None:
    from sqlalchemy import create_engine, update
    from jm_hosted.db.models import monthly_usage
    from tests.p3_helpers import tenant

    tid, owner = tenant(db_client)
    engine = create_engine(migrated_url)
    with engine.begin() as conn:
        conn.execute(update(monthly_usage).where(monthly_usage.c.tenant_id == tid).values(plan="pro"))
    engine.dispose()
    space_ids = []
    for name, bound in (("original", "effective_until"), ("other", "effective_from")):
        created = db_client.post("/v1/spaces", headers=owner,
                                 json={**sample_space_config, "name": name, bound: "2027-01-01"})
        assert created.status_code == 201, created.text
        space_ids.append(created.json()["id"])
    original, other = space_ids
    score = score_case(db_client, original, owner, sample_score_input)
    body = {"receipt_id": score["receipt_id"], "evidence_id": "observation",
            "observed_at": datetime.now(timezone.utc).isoformat(), "executed_action": score["action"]}
    assert db_client.post(f"/v1/spaces/{original}/verify", headers=owner, json=body).status_code == 200
    assert db_client.post(f"/v1/spaces/{other}/verify", headers=owner, json=body).status_code == 404


def test_revision_once_on_admitted_update(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    set_plan(client, "tenant-a", "starter")
    scores = [score_case(client, created_space, headers, sample_score_input) for _ in range(20)]
    for item in scores[:-1]:
        body, _ = verify_case(client, created_space, headers, sample_score_input, item,
                              observed_at=datetime.now(timezone.utc))
    body, result = verify_case(client, created_space, headers, sample_score_input, scores[-1],
                                observed_at=datetime.now(timezone.utc))
    assert result["learned"] and result["revision"] == 1
    replay = client.post(f"/v1/spaces/{created_space}/verify", headers=headers, json=body)
    assert replay.status_code == 200 and replay.json()["revision"] == 1
