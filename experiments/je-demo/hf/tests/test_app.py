"""Focused API contract tests for the JE-HF adapter."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as adapter


class FakeHTTP:
    def request(self, method: str, path: str, **_: object) -> None:
        assert method == "DELETE" and path.startswith("/v1/spaces/")


class FakeJM:
    def __init__(self) -> None:
        self.space_id = uuid4()
        self.score_calls = 0
        self.verify_calls = 0
        self.deleted = False
        self._http = FakeHTTP()

    def create_space(self, name: str, categories: list[str], actions: list[str], factors: list[str], **kwargs: object) -> SimpleNamespace:
        assert name.startswith("je-demo-")
        assert categories == list(adapter.CATEGORIES)
        assert actions == list(adapter.ACTIONS)
        assert factors == list(adapter.FACTORS)
        prior = kwargs["prior"]
        assert isinstance(prior, list) and len(prior) == 4 * 4 * 6
        self.space_id = uuid4()
        return SimpleNamespace(id=self.space_id)

    def list_spaces(self, limit: int = 50) -> SimpleNamespace:
        assert limit == 1
        return SimpleNamespace(items=[])

    def score(self, space_id: str, category: str, factors: dict[str, float], reference: dict[str, str]) -> SimpleNamespace:
        self.score_calls += 1
        assert str(space_id) == str(self.space_id)
        assert category in adapter.CATEGORIES and set(factors) == set(adapter.FACTORS)
        assert reference["reference_id"].startswith("je-case-")
        return SimpleNamespace(receipt_id=uuid4(), action="discharge")

    def verify(self, space_id: str, receipt_id: UUID, evidence_id: str, observed_at: object, executed_action: str, **kwargs: object) -> SimpleNamespace:
        self.verify_calls += 1
        assert str(space_id) == str(self.space_id)
        assert isinstance(receipt_id, UUID) and evidence_id.startswith("je-case-")
        assert executed_action in adapter.ACTIONS and kwargs["factors"]
        return SimpleNamespace(gate=SimpleNamespace(status="CLOSED"), learned=True)

    def gate(self, space_id: str) -> SimpleNamespace:
        assert str(space_id) == str(self.space_id)
        return SimpleNamespace(categories=[SimpleNamespace(status="CLOSED")])

    def close(self) -> None:
        self.deleted = True


def test_replay_init_score_verify_and_status(monkeypatch) -> None:
    monkeypatch.delenv("JM_API_KEY", raising=False)
    with TestClient(adapter.create_app()) as client:
        initialized = client.post("/api/init", json={}).json()
        assert initialized["mode"] == "replay" and initialized["case"]["case_index"] == 0
        scored = client.post("/api/score", json={"space_id": initialized["space_id"], "case_index": 0}).json()
        assert scored["mode"] == "replay" and scored["scored_count"] == 1
        assert scored["frozen_recommendation"] == adapter.CASES[0]["replay"]["frozen_recommendation"]
        verified = client.post("/api/verify", json={"space_id": initialized["space_id"], "case_index": 0, "decision_id": scored["decision_id"]}).json()
        assert verified["verified_count"] == 1 and verified["next_case"]["case_index"] == 1
        assert client.get(f"/api/status/{initialized['space_id']}").json()["gate"] == "CLOSED"


def test_replay_score_is_idempotent_and_validates_scope(monkeypatch) -> None:
    monkeypatch.delenv("JM_API_KEY", raising=False)
    with TestClient(adapter.create_app()) as client:
        session = client.post("/api/init", json={}).json()["space_id"]
        first = client.post("/api/score", json={"space_id": session, "case_index": 1}).json()
        second = client.post("/api/score", json={"space_id": session, "case_index": 1}).json()
        assert first == second
        assert client.post("/api/score", json={"space_id": "unknown", "case_index": 0}).status_code == 422
        assert client.post("/api/score", json={"space_id": session, "case_index": 60}).status_code == 422


def test_live_session_calls_jm_and_reports_live(monkeypatch) -> None:
    monkeypatch.setenv("JM_API_KEY", "test-key")
    fake = FakeJM()
    with TestClient(adapter.create_app(lambda: fake)) as client:
        initialized = client.post("/api/init", json={}).json()
        assert initialized["mode"] == "live"
        scored = client.post("/api/score", json={"space_id": initialized["space_id"], "case_index": 0}).json()
        assert scored["mode"] == "live" and scored["jm_recommendation"] == "discharge"
        verified = client.post("/api/verify", json={"space_id": initialized["space_id"], "case_index": 0, "decision_id": scored["decision_id"]})
        assert verified.status_code == 200 and fake.score_calls == fake.verify_calls == 1


def test_live_failure_switches_to_replay(monkeypatch) -> None:
    monkeypatch.setenv("JM_API_KEY", "test-key")

    class Offline:
        def create_space(self, *args, **kwargs):
            raise RuntimeError("offline")

    with TestClient(adapter.create_app(lambda: Offline())) as client:
        initialized = client.post("/api/init", json={}).json()
        assert initialized["mode"] == "replay"


def test_health_reports_replay_without_a_key(monkeypatch) -> None:
    monkeypatch.delenv("JM_API_KEY", raising=False)
    with TestClient(adapter.create_app()) as client:
        assert client.get("/api/health").json() == {"jm_reachable": False, "latency_ms": 0.0, "mode": "replay"}


def test_reset_replaces_session_and_deletes_live_space(monkeypatch) -> None:
    monkeypatch.setenv("JM_API_KEY", "test-key")
    fake = FakeJM()
    with TestClient(adapter.create_app(lambda: fake)) as client:
        initialized = client.post("/api/init", json={}).json()
        reset = client.post("/api/reset", json={"space_id": initialized["space_id"]}).json()
        assert reset["mode"] == "live" and reset["space_id"] != initialized["space_id"]
        assert fake.deleted is True
