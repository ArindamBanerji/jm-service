"""Normalization helpers for generic webhook events.

The webhook surface deliberately has no provider-specific assumptions.  A small
JSONPath subset keeps the dependency footprint low while covering the paths
used by common CRM, support, and automation webhooks.
"""
from __future__ import annotations

from jm_hosted.timing import normalize_timestamp, parse_timestamp, server_now
from datetime import datetime, timezone
import math
import re
from typing import Any, Mapping


DEFAULT_MAPPING: dict[str, Any] = {
    "event_type_field": "$.type",
    "entity_hint_fields": ["$.email", "$.user.email", "$.account_id", "$.account.id"],
    "factor_fields": ["$.priority", "$.severity", "$.response_time_ms"],
    "timestamp_field": "$.created_at",
    "action_field": "$.action",
}

_PATH_PART = re.compile(r"(?:^\$|\.([A-Za-z_][A-Za-z0-9_-]*)|\[['\"]([^'\"]+)['\"]\])")
_MISSING = object()


def _parts(path: str) -> list[str]:
    """Parse ``$.a.b`` and ``$['a']['b']`` paths."""
    if not isinstance(path, str) or not path or not path.startswith("$"):
        raise ValueError("JSONPath must start with '$'")
    position = 0
    parts: list[str] = []
    while position < len(path):
        match = _PATH_PART.match(path, position)
        if match is None:
            raise ValueError("unsupported JSONPath syntax")
        position = match.end()
        part = match.group(1) or match.group(2)
        if part is not None:
            parts.append(part)
    return parts


def extract_path(document: Mapping[str, Any], path: str) -> Any:
    """Extract a value using the supported JSONPath subset."""
    value: Any = document
    for part in _parts(path):
        if not isinstance(value, Mapping) or part not in value:
            return _MISSING
        value = value[part]
    return value


def _coerce_factor(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            return None
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _timestamp(value: Any) -> str:
    if value is _MISSING or value is None:
        return server_now().isoformat()
    try:
        if isinstance(value, str):
            return parse_timestamp(value, assume_utc=True).isoformat()
        if isinstance(value, datetime) and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        if isinstance(value, (datetime, int, float)) and not isinstance(value, bool):
            return normalize_timestamp(value).isoformat()
    except ValueError:
        pass
    raise ValueError("Invalid event timestamp")


class EventNormalizer:
    """Validate tenant mappings and emit the shared ConnectorEvent shape."""

    mapping_keys = {
        "event_type_field", "entity_hint_fields", "factor_fields",
        "timestamp_field", "action_field",
    }

    def __init__(self, mapping: Mapping[str, Any] | None = None) -> None:
        candidate = dict(DEFAULT_MAPPING)
        if mapping is not None:
            candidate.update(dict(mapping))
        self.mapping = candidate

    @classmethod
    def validate_mapping(
        cls, mapping: Mapping[str, Any], sample: Mapping[str, Any] | None = None,
    ) -> tuple[list[str], list[str]]:
        if not isinstance(mapping, Mapping):
            raise ValueError("mapping must be an object")
        unknown = set(mapping) - cls.mapping_keys
        if unknown:
            raise ValueError("unknown mapping fields")
        effective = dict(DEFAULT_MAPPING)
        effective.update(dict(mapping))
        validated: list[str] = []
        warnings: list[str] = []
        for key in ("event_type_field", "timestamp_field", "action_field"):
            value = effective.get(key)
            if value is None and key == "action_field":
                continue
            if not isinstance(value, str):
                raise ValueError(f"{key} must be a JSONPath string")
            _parts(value)
            validated.append(key)
            if sample is not None and extract_path(sample, value) is _MISSING:
                warnings.append(f"sample does not contain {key}")
        for key in ("entity_hint_fields", "factor_fields"):
            value = effective.get(key, [])
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise ValueError(f"{key} must be a list of JSONPath strings")
            for path in value:
                _parts(path)
            validated.append(key)
            if sample is not None and not any(extract_path(sample, path) is not _MISSING for path in value):
                warnings.append(f"sample does not contain any {key}")
        return validated, warnings

    def normalize(self, payload: Mapping[str, Any], event_id: str) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise ValueError("event payload must be a JSON object")
        event_type = extract_path(payload, self.mapping["event_type_field"])
        if event_type is _MISSING or event_type in (None, ""):
            for key in ("event_type", "type", "kind", "name"):
                if payload.get(key) not in (None, ""):
                    event_type = payload[key]
                    break
            else:
                event_type = "generic_event"
        event_type = str(event_type)[:128]

        hints: list[dict[str, str]] = []
        for path in self.mapping.get("entity_hint_fields", []):
            value = extract_path(payload, path)
            if value is _MISSING or value in (None, ""):
                continue
            text = str(value)[:256]
            field = path.rsplit(".", 1)[-1].strip("[]'\"")
            hint: dict[str, str] = {"value": text}
            if "email" in field.lower() or "email" in path.lower():
                hint["email"] = text
            elif "account" in field.lower():
                hint["entity_type"] = "account"
            hints.append(hint)

        factors: dict[str, float] = {}
        for path in self.mapping.get("factor_fields", []):
            value = extract_path(payload, path)
            if value is _MISSING:
                continue
            number = _coerce_factor(value)
            if number is not None:
                factors[path.rsplit(".", 1)[-1].strip("[]'\"")] = number

        timestamp = extract_path(payload, self.mapping.get("timestamp_field", "$.created_at"))
        action_path = self.mapping.get("action_field")
        action = extract_path(payload, action_path) if action_path else _MISSING
        if action is _MISSING:
            for key in ("action", "resolution", "outcome"):
                if payload.get(key) not in (None, ""):
                    action = payload[key]
                    break
        properties = dict(payload)
        if action is not _MISSING and action not in (None, ""):
            properties["action"] = str(action)
        occurred_at = _timestamp(timestamp)
        event: dict[str, Any] = {
            "event_id": event_id,
            "source": "webhook",
            "source_id": event_id,
            "provider": "webhook",
            "event_type": event_type,
            "occurred_at": occurred_at,
            "properties": properties,
            "factors": factors,
            "entity_hints": hints,
            "raw": dict(payload),
            "kind": "timeline",
            "identity_fields_present": bool(hints),
        }
        # Dream's existing implicit-outcome seam uses ``approval_given`` as a
        # provider-neutral decision signal.  Preserve the source action in
        # properties while marking an explicit action for that pipeline.
        if action is not _MISSING and action not in (None, ""):
            event["action"] = str(action)
            event["approval_given"] = True
        for key in ("space_id", "category"):
            if isinstance(payload.get(key), str):
                event[key] = payload[key]
        event["timeline"] = dict(event)
        return event


__all__ = ["DEFAULT_MAPPING", "EventNormalizer", "extract_path"]
