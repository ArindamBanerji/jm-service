"""HubSpot CRM adapter.

Only the deterministic mock path is enabled in this release.  The live path
is intentionally an explicit ``NotImplementedError`` so tests cannot
accidentally make an external request; V3.1-02 can replace that branch with a
HubSpot CRM v3 client without changing the normalized contract.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from .base import ConnectorBase, NormalizedEvent, RawEvent


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class HubSpotMockAdapter(ConnectorBase):
    """Fixture-backed HubSpot contacts, deals and companies connector."""

    provider = "hubspot"
    rate_limit = 100
    rate_window_seconds = 10

    _entity_types = {"contact": "contact", "deal": "deal", "company": "company"}

    def __init__(
        self,
        fixtures: Sequence[Mapping[str, Any]] | None = None,
        *,
        mode: str = "mock",
        clock: Callable[[], datetime] = _utc_now,
        rate_limit: int | None = None,
    ) -> None:
        if mode not in {"mock", "live"}:
            raise ValueError("mode must be 'mock' or 'live'")
        self.mode = mode
        self.clock = clock
        self.rate_limit = rate_limit if rate_limit is not None else self.rate_limit
        self._fixtures = [dict(item) for item in (fixtures if fixtures is not None else self.default_fixtures())]
        self._offset = 0
        self._request_times: list[datetime] = []
        self._request_count = 0
        self._rate_limit_hits = 0
        self._last_poll_at: datetime | None = None
        self._error_count = 0
        self._last_error: str | None = None

    @classmethod
    def default_fixtures(cls) -> list[RawEvent]:
        """Small, representative fixture set used when no fixture is supplied."""
        at = "2026-01-01T12:00:00+00:00"
        return [
            {
                "event_id": "hs-contact-1",
                "event_type": "contact.created",
                "object_type": "contact",
                "object_id": "contact-1",
                "occurred_at": at,
                "properties": {"firstname": "Ada", "lastname": "Lovelace", "email": "ada@example.com"},
                "associations": {"associatedCompanyId": "company-1"},
            },
            {
                "event_id": "hs-company-1",
                "event_type": "company.created",
                "object_type": "company",
                "object_id": "company-1",
                "occurred_at": at,
                "properties": {"name": "Analytical Engines"},
            },
            {
                "event_id": "hs-deal-1",
                "event_type": "deal.created",
                "object_type": "deal",
                "object_id": "deal-1",
                "occurred_at": at,
                "properties": {"dealname": "Engine renewal", "dealstage": "appointmentscheduled", "amount": "1200"},
                "associations": {"contactIds": ["contact-1"], "companyIds": ["company-1"]},
            },
            {
                "event_id": "hs-deal-stage-1",
                "event_type": "deal.stage_changed",
                "object_type": "deal",
                "object_id": "deal-1",
                "occurred_at": at,
                "properties": {"dealstage": "closedwon"},
                "change": {"field": "dealstage", "old_value": "appointmentscheduled", "new_value": "closedwon"},
                "associations": {"contactIds": ["contact-1"]},
            },
            {
                "event_id": "hs-contact-property-1",
                "event_type": "contact.property_changed",
                "object_type": "contact",
                "object_id": "contact-1",
                "occurred_at": at,
                "properties": {"lifecyclestage": "customer"},
                "change": {"field": "lifecyclestage", "old_value": "lead", "new_value": "customer"},
            },
        ]

    def poll(self, *, cursor: str | None = None, limit: int = 100) -> list[RawEvent]:
        if self.mode == "live":
            raise NotImplementedError("HubSpot live CRM v3 calls are provided by V3.1-02")
        now = self.clock()
        self._request_times = [stamp for stamp in self._request_times
                               if now - stamp < timedelta(seconds=self.rate_window_seconds)]
        if len(self._request_times) >= self.rate_limit:
            self._last_poll_at = now
            self._last_error = "HubSpot free-tier rate limit exceeded"
            self._rate_limit_hits += 1
            return []
        self._request_times.append(now)
        self._request_count += 1
        self._last_poll_at = now
        self._last_error = None
        start = self._offset if cursor is None else self._cursor_offset(cursor)
        batch = self.bounded_batch(self._fixtures[start:], limit)
        self._offset = start + len(batch)
        return batch

    def _cursor_offset(self, cursor: str) -> int:
        for index, item in enumerate(self._fixtures):
            if str(item.get("event_id", "")) == cursor:
                return index + 1
        return 0

    def normalize(self, raw_event: Mapping[str, Any]) -> NormalizedEvent:
        object_type = str(raw_event.get("object_type", "")).casefold()
        if object_type not in self._entity_types:
            self._error_count += 1
            raise ValueError(f"unsupported HubSpot object type: {object_type!r}")
        properties = dict(raw_event.get("properties") or {})
        associations = dict(raw_event.get("associations") or {})
        entity_type = self._entity_types[object_type]
        event_type = str(raw_event.get("event_type", "updated"))
        change = dict(raw_event.get("change") or {})
        field = change.get("field") or raw_event.get("propertyName")
        old_value = change.get("old_value", raw_event.get("previousValue"))
        new_value = change.get("new_value", raw_event.get("propertyValue"))
        identity_fields_present = self._has_identity_fields(object_type, properties)
        normalized: NormalizedEvent = {
            "event_id": str(raw_event.get("event_id") or f"{object_type}:{raw_event.get('object_id')}"),
            "source": self.provider,
            "source_id": str(raw_event.get("object_id", "")),
            "object_type": object_type,
            "operation": str(raw_event.get("event_type", "updated")).split(".", 1)[-1],
            "entity_type": entity_type,
            "display_name": self._display_name(object_type, properties, raw_event),
            "email": str(properties.get("email", "")).strip() or None,
            "properties": properties,
            "associations": associations,
            "occurred_at": raw_event.get("occurred_at"),
            "raw": dict(raw_event),
            "kind": "entity",
            "identity_fields_present": identity_fields_present,
        }
        if event_type in {"deal.stage_changed", "contact.property_changed"} or change:
            normalized["kind"] = "timeline"
            normalized["timeline"] = {
                "event_type": "updated",
                "source": self.provider,
                "source_id": str(raw_event.get("object_id", "")),
                "event_data": {
                    "provider_event": event_type,
                    "field": field,
                    "old_value": old_value,
                    "new_value": new_value,
                    "properties": properties,
                },
                "created_at": raw_event.get("occurred_at"),
            }
        return normalized

    @staticmethod
    def _display_name(object_type: str, properties: Mapping[str, Any], raw: Mapping[str, Any]) -> str:
        if object_type == "contact":
            name = " ".join(str(properties.get(key, "")).strip()
                            for key in ("firstname", "lastname") if properties.get(key))
            return name or str(properties.get("email") or raw.get("object_id") or "Unknown contact")
        return str(properties.get("name") or properties.get("dealname") or raw.get("object_id") or object_type)

    @staticmethod
    def _has_identity_fields(object_type: str, properties: Mapping[str, Any]) -> bool:
        if object_type == "contact":
            return any(properties.get(key) for key in ("firstname", "lastname", "name", "email"))
        return any(properties.get(key) for key in ("name", "dealname"))

    def health(self) -> dict[str, Any]:
        now = self.clock()
        active = [stamp for stamp in self._request_times
                  if now - stamp < timedelta(seconds=self.rate_window_seconds)]
        self._request_times = active
        status = "rate_limited" if len(active) >= self.rate_limit else ("error" if self._last_error else "ok")
        return {
            "provider": self.provider,
            "mode": self.mode,
            "status": status,
            "last_poll_at": self.isoformat(self._last_poll_at),
            "error_count": self._error_count,
            "last_error": self._last_error,
            "requests_in_window": len(active),
            "request_count": self._request_count,
            "rate_limit_hits": self._rate_limit_hits,
            "rate_limit": self.rate_limit,
            "rate_window_seconds": self.rate_window_seconds,
            "rate_limit_remaining": max(self.rate_limit - len(active), 0),
        }


# Names used by early integration prototypes; retain them as harmless aliases.
HubSpotAdapter = HubSpotMockAdapter
HubSpotConnector = HubSpotMockAdapter
