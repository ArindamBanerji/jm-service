from __future__ import annotations

import socket
from typing import Any, cast

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from jm_hosted.main import create_app, feedback


class _BrokenSessions:
    async def __aenter__(self) -> Any:
        raise SQLAlchemyError("database offline")

    async def __aexit__(self, *_args: object) -> None:
        return None


class _RevisionResult:
    def __init__(self, revision: str) -> None:
        self.revision = revision

    def scalar_one(self) -> str:
        return self.revision


class _RevisionSession:
    def __init__(self, revision: str) -> None:
        self.revision = revision

    async def execute(self, _query: object) -> _RevisionResult:
        return _RevisionResult(self.revision)

    async def __aenter__(self) -> "_RevisionSession":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


class _RevisionStore:
    def __init__(self, revision: str) -> None:
        self.revision = revision

    def sessions(self) -> _RevisionSession:
        return _RevisionSession(self.revision)

    async def close(self) -> None:
        return None


def test_health_ok_when_database_is_connected(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"


def test_health_unavailable_when_database_is_unreachable(client: TestClient) -> None:
    class BrokenStore:
        def sessions(self) -> _BrokenSessions:
            return _BrokenSessions()

        async def close(self) -> None:
            return None

    cast(Any, client.app).state.store = BrokenStore()
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_health_checks_expected_alembic_revision(client: TestClient) -> None:
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    assert head is not None
    cast(Any, client.app).state.store = _RevisionStore(head)
    assert client.get("/health").json()["status"] == "ok"
    cast(Any, client.app).state.store = _RevisionStore("010_self_serve_auth")
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_health_returns_unavailable_for_refused_postgres_connection(monkeypatch, api_environment) -> None:
    # Reserve a loopback port without listening so the real asyncpg connect is refused.
    async def skip_feedback_replay(*_args: Any, **_kwargs: Any) -> None:
        # This test probes readiness after a refused connection; queued feedback
        # replay is covered by the feedback test module and must not mask health.
        return None

    monkeypatch.setattr(feedback, "replay_queued_feedback", skip_feedback_replay)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
        monkeypatch.setenv("DATABASE_URL", f"postgresql://probe@127.0.0.1:{port}/probe")
        monkeypatch.setenv("JM_VERSION", "refusal-probe")
        monkeypatch.setenv("JM_DB_SCHEMA", "jm")
        with TestClient(create_app()) as api:
            response = api.get("/health")
            assert response.status_code == 503
            assert response.json() == {"status": "unavailable", "version": "refusal-probe",
                                       "stage": "database", "error": "database_unavailable"}


def test_free_jev_report_is_available_without_full_analytics(
    client: TestClient, headers: dict[str, str], sample_space_config: dict
) -> None:
    created = client.post("/v1/spaces", headers=headers, json=sample_space_config)
    assert created.status_code == 201
    response = client.get(f"/v1/spaces/{created.json()['id']}/jev/report", headers=headers)
    assert response.status_code == 200
    assert response.json()["scored"] == 0


def test_free_can_read_score_receipt(
    client: TestClient, headers: dict[str, str], sample_space_config: dict,
    sample_score_input: dict,
) -> None:
    created = client.post("/v1/spaces", headers=headers, json=sample_space_config)
    assert created.status_code == 201
    response = client.post(
        f"/v1/spaces/{created.json()['id']}/score",
        headers=headers,
        json=sample_score_input,
    )
    assert response.status_code == 201
    assert response.json()["receipt_id"]
