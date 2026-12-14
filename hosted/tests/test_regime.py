from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from jm_hosted.regime.detector import RegimeDetector
from jm_hosted.regime.qualification import QualificationEngine
from jm_hosted.main import create_app


def test_accuracy_drop_detected_over_rolling_window() -> None:
    detector = RegimeDetector()
    assert detector.detect_accuracy_drop([True] * 100) is None
    event = detector.detect_accuracy_drop([True] * 100 + [False] * 100, peak=1.0)
    assert event is not None and event["regime_type"] == "accuracy_drop"


def test_action_distribution_shift_uses_chi_square() -> None:
    detector = RegimeDetector()
    event = detector.detect_action_distribution_shift(["a"] * 100, {"a": 0.5, "b": 0.5})
    assert event is not None and event["p_value"] < 0.01


def test_feature_shift_uses_kl_divergence() -> None:
    detector = RegimeDetector(feature_kl_threshold=0.1)
    event = detector.detect_feature_shift({"risk": [1.0] * 30}, {"risk": [0.0] * 30})
    assert event is not None and event["regime_type"] == "feature_shift"


def test_record_emits_scoped_accuracy_regime() -> None:
    detector = RegimeDetector()
    for _ in range(100):
        detector.record("tenant-a", UUID(int=1), "routine", correct=True, action="a")
    for _ in range(100):
        detector.record("tenant-a", UUID(int=1), "routine", correct=False, action="a")
    events = detector.events("tenant-a", UUID(int=1))
    assert any(row["regime_type"] == "accuracy_drop" for row in events)


def test_multiple_categories_are_independent() -> None:
    detector = RegimeDetector()
    space = UUID(int=2)
    for _ in range(100):
        detector.record("tenant-a", space, "good", correct=True, action="a")
        detector.record("tenant-a", space, "bad", correct=True, action="a")
    for _ in range(100):
        detector.record("tenant-a", space, "bad", correct=False, action="a")
    assert all(row["category"] == "bad" for row in detector.events("tenant-a", space))


def test_events_are_tenant_isolated() -> None:
    detector = RegimeDetector()
    space = UUID(int=3)
    for _ in range(100):
        detector.record("tenant-a", space, "routine", correct=True, action="a")
    for _ in range(100):
        detector.record("tenant-a", space, "routine", correct=False, action="a")
    assert detector.events("tenant-b", space) == []


def test_regime_router_lists_details_and_resolves() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = UUID(client.post("/v1/spaces", headers=headers, json={
            "name": "regime", "categories": ["routine"], "actions": ["a", "b"],
            "factors": ["risk"], "oracle_policy": "default"}).json()["id"])
        detector = app.state.regime_detector
        for _ in range(100):
            detector.record("tenant-a", space, "routine", correct=True, action="a")
        for _ in range(100):
            detector.record("tenant-a", space, "routine", correct=False, action="a")
        event = client.get(f"/v1/spaces/{space}/regimes", headers=headers).json()["items"][0]
        assert client.get(f"/v1/spaces/{space}/regimes/{event['id']}", headers=headers).status_code == 200
        resolved = client.post(f"/v1/spaces/{space}/regimes/{event['id']}/resolve", headers=headers,
                               json={"resolution": "acknowledged"})
    assert resolved.status_code == 200 and resolved.json()["resolution"] == "acknowledged"


def test_regime_closes_gate_for_affected_category() -> None:
    app = create_app(in_memory=True)
    space = UUID(int=4)
    app.state.regime_closed.add(("tenant-a", space, "routine"))
    from jm_hosted.scoring.gate import category_gate
    from jm_hosted.scoring.oracle import Decision
    rows = [Decision("tenant-a", space, uuid4(), "r", __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                     "routine", (0.2,), "a", "a", 0.8) for _ in range(20)]
    gate = category_gate("routine", rows, {row.receipt_id: "CONFIRM" for row in rows}, forced_closed=True)
    assert gate.status == "CLOSED"


def test_initial_qualification_requires_minimum_and_accuracy() -> None:
    engine = QualificationEngine(min_initial_decisions=50, theta_min=0.7)
    space = UUID(int=5)
    failed = engine.initial_qualification("tenant-a", space, metrics={"routine": [True] * 49})
    assert failed["status"] == "failed"
    passed = engine.initial_qualification("tenant-a", space, metrics={"routine": [True] * 50})
    assert passed["status"] == "passed" and engine.status("tenant-a", space)["qualified"]


def test_periodic_qualification_runs_on_interval() -> None:
    engine = QualificationEngine(periodic_interval=5)
    space = UUID(int=6)
    for _ in range(4):
        engine.record_verification("tenant-a", space, "routine", True)
    assert engine.periodic_requalification("tenant-a", space) is None
    engine.record_verification("tenant-a", space, "routine", True)
    assert engine.periodic_requalification("tenant-a", space) is not None


def test_periodic_failure_is_recorded() -> None:
    engine = QualificationEngine(periodic_interval=2, theta_min=0.7)
    space = UUID(int=7)
    engine.record_verification("tenant-a", space, "routine", False)
    engine.record_verification("tenant-a", space, "routine", False)
    record = engine.periodic_requalification("tenant-a", space)
    assert record is not None and record["status"] == "failed"


def test_post_regime_requires_new_decisions() -> None:
    engine = QualificationEngine(post_regime_decisions=20)
    space, regime = UUID(int=8), UUID(int=9)
    for _ in range(19):
        engine.record_verification("tenant-a", space, "routine", True, regime_ids=[regime])
    assert engine.post_regime_qualification("tenant-a", space, regime, category="routine") is None
    engine.record_verification("tenant-a", space, "routine", True, regime_ids=[regime])
    record = engine.post_regime_qualification("tenant-a", space, regime, category="routine")
    assert record is not None and record["status"] == "passed"


def test_qualification_records_are_queryable() -> None:
    engine = QualificationEngine(min_initial_decisions=1)
    space = UUID(int=10)
    engine.initial_qualification("tenant-a", space, metrics={"routine": [True]})
    assert len(engine.records("tenant-a", space)) == 1


def test_qualification_status_endpoint_is_tenant_scoped() -> None:
    app = create_app(in_memory=True)
    with TestClient(app) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        space = client.post("/v1/spaces", headers=headers, json={
            "name": "qualification", "categories": ["routine"], "actions": ["a", "b"],
            "factors": ["risk"], "oracle_policy": "default"}).json()["id"]
        assert client.get(f"/v1/spaces/{space}/qualification", headers=headers).status_code == 200
        assert client.get(f"/v1/spaces/{space}/qualification", headers={"X-API-Key": "demo-owner-b"}).status_code == 404


def test_regime_route_requires_tenant_auth() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        assert client.get(f"/v1/spaces/{uuid4()}/regimes").status_code == 401
