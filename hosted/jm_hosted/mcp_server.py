"""Standalone MCP client for the hosted Judgment Memory API."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import Any, Mapping
from uuid import uuid4

import httpx

from jm_hosted.mcp_tools import TOOL_DEFINITIONS


class JMConnectionError(RuntimeError):
    """A clear, agent-readable failure talking to JM."""


def _config() -> tuple[str, str]:
    api_key = os.environ.get("JM_API_KEY", "").strip()
    base_url = os.environ.get("JM_BASE_URL", "").strip().rstrip("/")
    if not api_key:
        raise JMConnectionError("JM_API_KEY is not set; configure a JM API key before using the tools")
    if not base_url:
        raise JMConnectionError("JM_BASE_URL is not set; configure the hosted JM URL before using the tools")
    return api_key, base_url


async def _request(
    method: str, path: str, body: Mapping[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    try:
        api_key, base_url = _config()
    except JMConnectionError as exc:
        return {"error": str(exc)}
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=15.0, headers=headers) as client:
            response = await client.request(method, path, json=dict(body) if body is not None else None)
    except (httpx.TimeoutException, httpx.RequestError) as exc:
        return {"error": f"JM API unreachable: {exc.__class__.__name__}"}
    try:
        result = response.json()
    except ValueError:
        result = {"detail": response.text}
    if not isinstance(result, dict):
        result = {"result": result}
    if response.is_error:
        detail = result.get("detail", result)
        return {"error": f"JM API returned HTTP {response.status_code}: {detail}"}
    return result


async def jm_score(
    space_id: str, category: str, factors: dict[str, float], reference_id: str = "mcp-decision",
) -> dict[str, Any]:
    """Score a decision in a JM space."""
    result = await _request("POST", f"/v1/spaces/{space_id}/score", {
        "reference": {"reference_id": reference_id}, "category": category, "factors": factors,
    }, idempotency_key=str(uuid4()))
    if "action" in result and "recommendation" not in result:
        result["recommendation"] = result["action"]
    return result


async def jm_verify(space_id: str, receipt_id: str, outcome: Any) -> dict[str, Any]:
    """Verify a scored decision and return the resulting gate/accuracy state."""
    if isinstance(outcome, Mapping):
        action = outcome.get("executed_action", outcome.get("action", outcome.get("resolved_action")))
        evidence_id = outcome.get("evidence_id", f"mcp-{receipt_id}")
        observed_at = outcome.get("observed_at")
    else:
        action, evidence_id, observed_at = outcome, f"mcp-{receipt_id}", None
    if not isinstance(action, str) or not action.strip():
        return {"error": "outcome must contain a non-empty action or executed_action"}
    if not isinstance(evidence_id, str) or not evidence_id.strip():
        return {"error": "outcome evidence_id must be a non-empty string"}
    if not isinstance(observed_at, str) or not observed_at:
        observed_at = datetime.now(timezone.utc).isoformat()  # TIMING-SAFE: server-owned UTC timestamp
    return await _request("POST", f"/v1/spaces/{space_id}/verify", {
        "receipt_id": receipt_id, "evidence_id": evidence_id,
        "observed_at": observed_at, "executed_action": action,
    })


async def jm_gate_status(space_id: str) -> dict[str, Any]:
    """Return per-category conservation gate status."""
    return await _request("GET", f"/v1/spaces/{space_id}/gate")


async def jm_send_event(payload: dict[str, Any], idempotency_key: str | None = None) -> dict[str, Any]:
    """Send a generic source event to JM."""
    try:
        key = idempotency_key or str(uuid4())
        result = await _request("POST", "/v1/events", payload, idempotency_key=key)
        if "error" not in result:
            result.setdefault("idempotency_key", key)
        return result
    except (TypeError, ValueError) as exc:
        return {"error": f"Event payload is invalid: {exc}"}


async def jm_create_space(
    name: str, categories: list[str], actions: list[str], factors: list[str],
) -> dict[str, Any]:
    """Create and return a JM decision-learning space."""
    result = await _request("POST", "/v1/spaces", {
        "name": name, "categories": categories, "actions": actions,
        "factors": factors, "oracle_policy": "mcp_default",
    })
    if "id" in result:
        result.setdefault("space_id", result["id"])
    return result


def _build_server() -> Any:
    """Build an MCP server, supporting both MCP SDK generations in the wild."""
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore[import-not-found,attr-defined]

        server: Any = FastMCP("Judgment Memory")
    except (ImportError, ModuleNotFoundError):
        from mcp.server.mcpserver import MCPServer  # type: ignore[import-not-found]

        server = MCPServer(name="Judgment Memory")
    for name, function in {
        "jm_score": jm_score, "jm_verify": jm_verify, "jm_gate_status": jm_gate_status,
        "jm_send_event": jm_send_event, "jm_create_space": jm_create_space,
    }.items():
        definition = TOOL_DEFINITIONS[name]
        server.add_tool(function, name=name, description=definition["description"])
    return server


def main() -> None:
    """Run the stdio MCP server as ``python -m jm_hosted.mcp_server``."""
    server = _build_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()


__all__ = ["JMConnectionError", "jm_score", "jm_verify", "jm_gate_status", "jm_send_event", "jm_create_space", "main"]
