"""Append-only graduation ledger and export contracts."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest

from jm_hosted.models import Gate
from jm_hosted.scoring.graduation import GraduationLedger, record_gate_transition


def _gate(verified: int = 20, accuracy: float = 1.0,
          status: Literal["OPEN", "CLOSED"] = "OPEN") -> Gate:
    return Gate(category="support", verified=verified, alpha=1.0, q=accuracy,
                signal=1.0, theta=.5, status=status, evidence_basis="reported",
                reported_count=verified, attested_count=0)


def test_gate_transition_creates_ledger_entry(client: TestClient) -> None:
    space = client.post("/v1/spaces", headers={"X-API-Key": "demo-owner-a"}, json={
        "name": "graduation", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    app = cast(Any, client.app)
    result = asyncio.run(record_gate_transition(SimpleNamespace(app=app), "tenant-a", UUID(space), "support", _gate(), 20))
    assert result is not None and result["new_level"] == "PROPOSE"


def test_ledger_is_append_only() -> None:
    ledger = GraduationLedger()
    space = uuid4()
    ledger.record_transition("t", space, "support", "SHADOW", "PROPOSE", {"verified_count": 20}, "threshold_met")
    with pytest.raises(ValueError):
        ledger.record_transition("t", space, "support", "SHADOW", "ACT", {}, "admin_override")
    assert len(ledger.records) == 1


def test_evidence_snapshot_matches_gate() -> None:
    ledger = GraduationLedger()
    record = ledger.observe("t", uuid4(), "support", _gate(verified=25, accuracy=.9), 22)
    assert record is not None
    assert record.evidence_snapshot["verified_count"] == 25
    assert record.evidence_snapshot["correct_count"] == 22
    assert record.evidence_snapshot["conservation_check"] == "OPEN"


def test_regime_shift_creates_propose_to_shadow() -> None:
    ledger = GraduationLedger()
    space = uuid4()
    ledger.observe("t", space, "support", _gate(), 20)
    record = ledger.observe("t", space, "support", _gate(status="CLOSED"), 20,
                            trigger="regime_shift", forced_shadow=True)
    assert record is not None
    assert (record.previous_level, record.new_level, record.trigger) == ("PROPOSE", "SHADOW", "regime_shift")


def test_requalification_creates_shadow_to_propose() -> None:
    ledger = GraduationLedger()
    record = ledger.observe("t", uuid4(), "support", _gate(), 20, trigger="requalification_passed")
    assert record is not None and record.trigger == "requalification_passed"


def test_admin_override_is_recorded() -> None:
    ledger = GraduationLedger()
    record = ledger.record_transition("t", uuid4(), "support", "SHADOW", "ACT", {}, "admin_override")
    assert record.trigger == "admin_override"


def test_export_returns_json_and_csv(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "export", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    app = cast(Any, client.app)
    asyncio.run(record_gate_transition(SimpleNamespace(app=app), "tenant-a", UUID(space), "support", _gate(), 20))
    json_result = client.get(f"/v1/spaces/{space}/graduation/export", headers=headers)
    csv_result = client.get(f"/v1/spaces/{space}/graduation/export?format=csv", headers=headers)
    assert json_result.status_code == 200 and len(json_result.json()["items"]) == 1
    assert csv_result.status_code == 200 and "previous_level" in csv_result.text


def test_summary_has_days_and_next_threshold(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "summary", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    result = client.get(f"/v1/spaces/{space}/graduation/summary", headers=headers).json()
    assert result["items"][0]["current_level"] == "SHADOW"
    assert result["items"][0]["next_threshold"]["verified_count"] == 20


def test_pagination_works(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "pages", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    app = cast(Any, client.app)
    ledger = app.state.graduation_ledgers.setdefault(("tenant-a", UUID(space)), GraduationLedger())
    ledger.record_transition("tenant-a", UUID(space), "support", "SHADOW", "PROPOSE", {}, "threshold_met")
    ledger.record_transition("tenant-a", UUID(space), "support", "PROPOSE", "ACT", {}, "admin_override")
    result = client.get(f"/v1/spaces/{space}/graduation?limit=1", headers=headers).json()
    assert len(result["items"]) == 1 and result["next_cursor"] == "1"


def test_tenant_isolation(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-b"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "tenant-private", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    denied = client.get(f"/v1/spaces/{space}/graduation", headers={"X-API-Key": "demo-owner-a"})
    assert denied.status_code == 404


def test_nested_evidence_is_immutable() -> None:
    ledger = GraduationLedger()
    evidence = {"transfer": {"verified": 30}}
    entry = ledger.record_transition("tenant", uuid4(), "routine", "SHADOW", "SHADOW", evidence, "transfer_applied")
    evidence["transfer"]["verified"] = 0
    entry.evidence_snapshot["transfer"]["verified"] = 1
    ledger.records[0].evidence_snapshot["transfer"]["verified"] = 2
    assert ledger.records[0].evidence_snapshot["transfer"]["verified"] == 30


def test_summary_includes_later_pages(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "history", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    ledger = GraduationLedger()
    cast(Any, client.app).state.graduation_ledgers["tenant-a", UUID(space)] = ledger
    for _ in range(100):
        ledger.record_transition("tenant-a", UUID(space), "support", "SHADOW", "SHADOW", {}, "transfer_applied")
    ledger.record_transition("tenant-a", UUID(space), "support", "SHADOW", "PROPOSE", {}, "threshold_met")
    response = client.get(f"/v1/spaces/{space}/graduation/summary", headers=headers)
    assert response.json()["items"][0]["current_level"] == "PROPOSE"
    assert client.get(f"/v1/spaces/{space}/graduation?cursor=-1", headers=headers).status_code == 400


def test_unverified_issuance_can_demote_a_graduated_category(client: TestClient) -> None:
    headers = {"X-API-Key": "demo-owner-a"}
    space = client.post("/v1/spaces", headers=headers, json={
        "name": "window", "categories": ["support"], "actions": ["yes", "no"],
        "factors": ["urgency"], "oracle_policy": "fixture",
    }).json()["id"]
    state = cast(Any, client.app).state
    for index in range(121):
        scored = client.post(f"/v1/spaces/{space}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                             json={"reference": {"reference_id": f"case-{index}"},
                                   "category": "support", "factors": {"urgency": 0.5}})
        assert scored.status_code == 201
        if index < 20:
            state.finals[UUID(scored.json()["receipt_id"])] = "CONFIRM"
    ledger = state.graduation_ledgers["tenant-a", UUID(space)]
    assert [entry.new_level for entry in ledger.records] == ["PROPOSE", "SHADOW"]
    assert ledger.records[-1].receipt_id is not None
