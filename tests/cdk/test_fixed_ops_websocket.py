"""D06 fixed-operations event channel and read-model proofs."""

from __future__ import annotations

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from experiments.cdk.fixed_ops.live_adapter import FixedOpsAdapter, ScoreInput, create_app


ORIGIN = "http://localhost:4173"
FACTORS = (0.5, 0.5, 0.5, 0.5, 0.5, 0.5)


def score_payload(key: str = "ws-score-1") -> dict[str, object]:
    return ScoreInput(scenario="CDK-06", store="honda/dallas", kind="attendance", category="maintenance", case_id=key, idempotency_key=key, factors=FACTORS).model_dump()


def test_websocket_valid_scope_is_accepted() -> None:
    with TestClient(create_app(FixedOpsAdapter())) as client:
        with client.websocket_connect("/cdk/live/fixed-ops/events", headers={"origin": ORIGIN}) as socket:
            socket.send_json({"scenario": "CDK-06", "store": "honda/dallas"})
            assert socket.receive_json()["type"] == "accepted"


def test_websocket_invalid_scope_closes_4001() -> None:
    with TestClient(create_app(FixedOpsAdapter())) as client:
        with client.websocket_connect("/cdk/live/fixed-ops/events", headers={"origin": ORIGIN}) as socket:
            socket.send_json({"scenario": "unknown", "store": "honda/dallas"})
            try:
                socket.receive_json()
            except WebSocketDisconnect as error:
                assert error.code == 4001
            else:
                raise AssertionError("invalid scope was not closed")


def test_score_pushes_event_to_connected_socket() -> None:
    adapter = FixedOpsAdapter()
    with TestClient(create_app(adapter)) as client:
        with client.websocket_connect("/cdk/live/fixed-ops/events", headers={"origin": ORIGIN}) as socket:
            socket.send_json({"scenario": "CDK-06", "store": "honda/dallas"})
            socket.receive_json()
            response = client.post("/cdk/live/fixed-ops/score", json=score_payload())
            event = socket.receive_json()
            assert response.status_code == 200 and event["type"] == "score"
            assert event["payload"]["receipt_id"] == response.json()["receipt_id"]


def test_verify_pushes_verdict_event() -> None:
    adapter = FixedOpsAdapter()
    with TestClient(create_app(adapter)) as client:
        with client.websocket_connect("/cdk/live/fixed-ops/events", headers={"origin": ORIGIN}) as socket:
            socket.send_json({"scenario": "CDK-06", "store": "honda/dallas"})
            socket.receive_json()
            scored = client.post("/cdk/live/fixed-ops/score", json=score_payload("ws-score-verify")).json()
            socket.receive_json()
            verified = client.post("/cdk/live/fixed-ops/verify", json={"receipt_id": scored["receipt_id"], "executed_action": scored["recommended"], "outcome_ref": "ro-1", "idempotency_key": "ws-verify"})
            event = socket.receive_json()
            assert verified.status_code == 200 and event["type"] == "verify"
            assert event["payload"]["verdict"] == "CONFIRM"


def test_reconnect_replays_missed_events() -> None:
    adapter = FixedOpsAdapter()
    with TestClient(create_app(adapter)) as client:
        with client.websocket_connect("/cdk/live/fixed-ops/events", headers={"origin": ORIGIN}) as socket:
            socket.send_json({"scenario": "CDK-06", "store": "honda/dallas"})
            socket.receive_json()
        client.post("/cdk/live/fixed-ops/score", json=score_payload("ws-reconnect"))
        with client.websocket_connect("/cdk/live/fixed-ops/events", headers={"origin": ORIGIN}) as socket:
            socket.send_json({"scenario": "CDK-06", "store": "honda/dallas", "last_sequence": 0})
            assert socket.receive_json()["type"] == "accepted"
            assert socket.receive_json()["type"] == "score"


def test_pruned_sequence_requires_snapshot() -> None:
    adapter = FixedOpsAdapter()
    for index in range(1001):
        adapter._record_event("gate", "CDK-06", "honda/dallas", "maintenance", status="OPEN", index=index)
    with TestClient(create_app(adapter)) as client:
        with client.websocket_connect("/cdk/live/fixed-ops/events", headers={"origin": ORIGIN}) as socket:
            socket.send_json({"scenario": "CDK-06", "store": "honda/dallas", "last_sequence": 0})
            assert socket.receive_json()["type"] == "snapshot_required"
            try:
                socket.receive_json()
            except WebSocketDisconnect as error:
                assert error.code == 4002
            else:
                raise AssertionError("pruned sequence was not closed")


def test_gates_return_six_categories() -> None:
    with TestClient(create_app(FixedOpsAdapter())) as client:
        response = client.get("/cdk/live/fixed-ops/gates", params={"scenario": "CDK-09", "store": "honda/dallas"})
        body = response.json()
        assert response.status_code == 200 and len(body["rows"]) == 6
        assert {row["status"] for row in body["rows"]} <= {"OPEN", "CLOSED"}


def test_ledger_pagination_and_summary_reconcile() -> None:
    with TestClient(create_app(FixedOpsAdapter())) as client:
        response = client.get("/cdk/live/fixed-ops/ledger", params={"store": "callahan/central", "period": "2026-12", "limit": 3})
        body = response.json()
        assert response.status_code == 200 and len(body["rows"]) == 3
        summary = body["summary"]
        assert summary["total_gross"] - summary["total_fee"] == summary["total_net"]
        assert summary["holdout_count"] + summary["scored_count"] == summary["total_eligible"]
        assert body["cursor"]


def test_factor_ranking_returns_ordered_six_factors() -> None:
    with TestClient(create_app(FixedOpsAdapter())) as client:
        body = client.get("/cdk/live/fixed-ops/factor-ranking", params={"scenario": "CDK-08", "store": "pacific/bayshore"}).json()
        assert len(body["factors"]) == 6
        assert body["factors"][0]["factor"] == "appointment_lead_time"


def test_snapshot_returns_state_and_latest_sequence() -> None:
    adapter = FixedOpsAdapter()
    with TestClient(create_app(adapter)) as client:
        client.post("/cdk/live/fixed-ops/score", json=score_payload("snapshot-score"))
        body = client.get("/cdk/live/fixed-ops/snapshot").json()
        assert body["receipt_count"] == 1
        assert body["latest_sequence"] >= 1
        assert body["mode"] == "replay"

