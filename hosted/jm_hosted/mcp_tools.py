"""MCP tool metadata shared by the JM MCP server and documentation tooling."""
from __future__ import annotations

from typing import Any


TOOL_DEFINITIONS: dict[str, dict[str, Any]] = {
    "jm_score": {
        "description": "Score a decision in a JM space. Returns the recommended action with confidence and conservation gate status.",
        "inputSchema": {"type": "object", "required": ["space_id", "category", "factors"], "properties": {
            "space_id": {"type": "string"}, "category": {"type": "string"},
            "factors": {"type": "object", "additionalProperties": {"type": "number"}},
            "reference_id": {"type": "string"},
        }},
        "outputSchema": {"type": "object"},
    },
    "jm_verify": {
        "description": "Verify a scored JM decision with its observed outcome and return the updated accuracy and gate.",
        "inputSchema": {"type": "object", "required": ["space_id", "receipt_id", "outcome"], "properties": {
            "space_id": {"type": "string"}, "receipt_id": {"type": "string"},
            "outcome": {"oneOf": [
                {"type": "string"},
                {"type": "object", "properties": {
                    "executed_action": {"type": "string"}, "action": {"type": "string"},
                    "evidence_id": {"type": "string"}, "observed_at": {"type": "string"},
                }},
            ], "description": "Executed action, or an object containing executed_action/action."},
        }},
        "outputSchema": {"type": "object"},
    },
    "jm_gate_status": {
        "description": "Check the conservation gate for a JM space and return per-category status.",
        "inputSchema": {"type": "object", "required": ["space_id"], "properties": {"space_id": {"type": "string"}}},
        "outputSchema": {"type": "object"},
    },
    "jm_send_event": {
        "description": "Send a generic JSON event to JM for tenant-scoped normalization and Dream enrichment.",
        "inputSchema": {"type": "object", "required": ["payload"], "properties": {
            "payload": {"type": "object"}, "idempotency_key": {"type": "string"},
        }},
        "outputSchema": {"type": "object"},
    },
    "jm_create_space": {
        "description": "Create a JM decision-learning space with categories, actions, and factor names.",
        "inputSchema": {"type": "object", "required": ["name", "categories", "actions", "factors"], "properties": {
            "name": {"type": "string"}, "categories": {"type": "array", "items": {"type": "string"}},
            "actions": {"type": "array", "items": {"type": "string"}},
            "factors": {"type": "array", "items": {"type": "string"}},
        }},
        "outputSchema": {"type": "object"},
    },
}


def tool_definitions() -> dict[str, dict[str, Any]]:
    """Return a defensive copy suitable for tests and generated docs."""
    return {name: dict(definition) for name, definition in TOOL_DEFINITIONS.items()}


__all__ = ["TOOL_DEFINITIONS", "tool_definitions"]
