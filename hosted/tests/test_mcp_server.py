"""MCP tool contracts stay independent from the hosted process internals."""
from __future__ import annotations

import asyncio
from uuid import UUID

import jm_hosted.mcp_server as server
from jm_hosted.mcp_tools import TOOL_DEFINITIONS, tool_definitions


def _run(awaitable):
    return asyncio.run(awaitable)


def test_score_tool_forwards_request(monkeypatch) -> None:
    async def fake(method, path, body=None, idempotency_key=None):
        assert method == "POST" and path.endswith("/score")
        assert UUID(idempotency_key).version == 4
        return {"action": "approve", "confidence": 0.9}
    monkeypatch.setattr(server, "_request", fake)
    result = _run(server.jm_score("space", "support", {"urgency": 0.8}))
    assert result["recommendation"] == "approve"


def test_verify_tool_returns_updated_accuracy(monkeypatch) -> None:
    async def fake(method, path, body=None, idempotency_key=None):
        assert path.endswith("/verify") and body["executed_action"] == "approve"
        return {"verdict": "CONFIRM", "accuracy": 1.0}
    monkeypatch.setattr(server, "_request", fake)
    assert _run(server.jm_verify("space", "receipt", "approve"))["accuracy"] == 1.0


def test_gate_status_tool(monkeypatch) -> None:
    async def fake(method, path, body=None, idempotency_key=None):
        assert method == "GET" and path.endswith("/gate")
        return {"categories": [{"status": "OPEN"}]}
    monkeypatch.setattr(server, "_request", fake)
    assert _run(server.jm_gate_status("space"))["categories"][0]["status"] == "OPEN"


def test_send_event_forwards_idempotency_key(monkeypatch) -> None:
    async def fake(method, path, body=None, idempotency_key=None):
        assert path == "/v1/events" and idempotency_key == "event-1"
        return {"event_id": "e1"}
    monkeypatch.setattr(server, "_request", fake)
    result = _run(server.jm_send_event({"type": "ticket"}, "event-1"))
    assert result["event_id"] == "e1"


def test_create_space_returns_space_id(monkeypatch) -> None:
    async def fake(method, path, body=None, idempotency_key=None):
        assert method == "POST" and path == "/v1/spaces"
        return {"id": "space-1"}
    monkeypatch.setattr(server, "_request", fake)
    assert _run(server.jm_create_space("demo", ["support"], ["approve", "deny"], ["urgency"]))["space_id"] == "space-1"


def test_missing_api_key_is_clear(monkeypatch) -> None:
    monkeypatch.delenv("JM_API_KEY", raising=False)
    monkeypatch.setenv("JM_BASE_URL", "https://example.test")
    result = _run(server.jm_score("space", "support", {"urgency": 0.5}))
    assert "JM_API_KEY" in result["error"]


def test_unreachable_is_graceful(monkeypatch) -> None:
    async def fake(*args, **kwargs):
        return {"error": "JM API unreachable: ConnectError"}
    monkeypatch.setattr(server, "_request", fake)
    assert "unreachable" in _run(server.jm_gate_status("space"))["error"]


def test_tool_descriptions_have_valid_schemas() -> None:
    assert set(tool_definitions()) == {"jm_score", "jm_verify", "jm_gate_status", "jm_send_event", "jm_create_space"}
    for name, definition in TOOL_DEFINITIONS.items():
        assert definition["description"]
        assert definition["inputSchema"]["type"] == "object", name
        assert definition["outputSchema"]["type"] == "object", name
