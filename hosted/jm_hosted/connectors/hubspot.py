"""HubSpot CRM v3 adapter with deterministic fixture fallback."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
import os
import random
import time
from typing import Any

import requests

from .base import ConnectorBase, NormalizedEvent, RawEvent


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


class HubSpotMockAdapter(ConnectorBase):
    """HubSpot connector supporting fixtures and an opt-in CRM v3 transport."""

    provider = "hubspot"
    rate_window_seconds = 10
    _entity_types = {"contact": "contact", "deal": "deal", "company": "company"}
    _properties = {
        "contacts": "email,firstname,lastname,company",
        "deals": "dealname,amount,dealstage,pipeline",
        "companies": "name,domain,industry",
    }

    def __init__(
        self,
        fixtures: Sequence[Mapping[str, Any]] | None = None,
        *,
        mode: str | None = None,
        api_key: str | None = None,
        tier: str | None = None,
        base_url: str = "https://api.hubapi.com",
        clock: Callable[[], datetime] = _utc_now,
        rate_limit: int | None = None,
        max_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        token = api_key if api_key is not None else os.environ.get("HUBSPOT_API_KEY", "")
        requested_mode = mode or ("live" if token else "mock")
        if requested_mode not in {"mock", "live"}:
            raise ValueError("mode must be 'mock' or 'live'")
        self.mode = "live" if requested_mode == "live" and token else "mock"
        self.api_key = token if self.mode == "live" else ""
        tier_value = tier or os.environ.get("HUBSPOT_TIER") or "free"
        self.tier = tier_value.casefold()
        if self.tier not in {"free", "pro"}:
            raise ValueError("tier must be 'free' or 'pro'")
        self.base_url = base_url.rstrip("/")
        self.clock = clock
        self.rate_limit = rate_limit if rate_limit is not None else (190 if self.tier == "pro" else 100)
        self.max_retries = max(0, max_retries)
        self.sleep = sleep
        self._fixtures = [dict(item) for item in (fixtures if fixtures is not None else self.default_fixtures())]
        self._offset = 0
        self._pages: dict[str, str | None] = {}
        self._next_type = 0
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
            {"event_id": "hs-contact-1", "event_type": "contact.created", "object_type": "contact",
             "object_id": "contact-1", "occurred_at": at,
             "properties": {"firstname": "Ada", "lastname": "Lovelace", "email": "ada@example.com"},
             "associations": {"associatedCompanyId": "company-1"}},
            {"event_id": "hs-company-1", "event_type": "company.created", "object_type": "company",
             "object_id": "company-1", "occurred_at": at, "properties": {"name": "Analytical Engines"}},
            {"event_id": "hs-deal-1", "event_type": "deal.created", "object_type": "deal", "object_id": "deal-1",
             "occurred_at": at, "properties": {"dealname": "Engine renewal", "dealstage": "appointmentscheduled", "amount": "1200"},
             "associations": {"contactIds": ["contact-1"], "companyIds": ["company-1"]}},
            {"event_id": "hs-deal-stage-1", "event_type": "deal.stage_changed", "object_type": "deal",
             "object_id": "deal-1", "occurred_at": at, "properties": {"dealstage": "closedwon"},
             "change": {"field": "dealstage", "old_value": "appointmentscheduled", "new_value": "closedwon"},
             "associations": {"contactIds": ["contact-1"]}},
            {"event_id": "hs-contact-property-1", "event_type": "contact.property_changed", "object_type": "contact",
             "object_id": "contact-1", "occurred_at": at, "properties": {"lifecyclestage": "customer"},
             "change": {"field": "lifecyclestage", "old_value": "lead", "new_value": "customer"}},
        ]

    def poll(self, *, cursor: str | None = None, limit: int = 100) -> list[RawEvent]:
        if limit < 1:
            return []
        if self.mode == "live":
            return self._poll_live(cursor=cursor, limit=limit)
        now = self.clock()
        self._prune_requests(now)
        if len(self._request_times) >= self.rate_limit:
            self._last_poll_at = now
            self._last_error = "HubSpot rate limit exceeded"
            self._rate_limit_hits += 1
            return []
        self._record_request(now)
        self._last_poll_at = now
        self._last_error = None
        start = self._offset if cursor is None else self._cursor_offset(cursor)
        batch = self.bounded_batch(self._fixtures[start:], limit)
        self._offset = start + len(batch)
        return batch

    def _poll_live(self, *, cursor: str | None, limit: int) -> list[RawEvent]:
        self._last_poll_at = self.clock()
        events: list[RawEvent] = []
        pages = self._pages.copy()
        kinds = tuple(self._properties)
        next_type = self._next_type
        try:
            for _ in kinds:
                kind = kinds[next_type]
                next_type = (next_type + 1) % len(kinds)
                # Worker cursors are event IDs. Provider page tokens are scoped to the object type.
                initial = cursor if kind == "contacts" and cursor and not cursor.startswith("hs-") else None
                batch, pages[kind] = self._fetch_objects(kind, self._properties[kind],
                    cursor=pages.get(kind, initial), limit=limit - len(events))
                events.extend(batch)
                if len(events) >= limit:
                    break
            self._attach_live_associations(events)
        except Exception as exc:
            self._error_count += 1
            self._last_error = type(exc).__name__
            raise
        self._pages, self._next_type = pages, next_type
        self._last_error = None
        return events

    def _fetch_objects(self, object_type: str, properties: str, *, cursor: str | None, limit: int) -> tuple[list[RawEvent], str | None]:
        after = cursor
        collected: list[RawEvent] = []
        singular_type = {"contacts": "contact", "deals": "deal", "companies": "company"}[object_type]
        while len(collected) < limit:
            params: dict[str, Any] = {"properties": properties, "limit": min(100, limit - len(collected))}
            if after:
                params["after"] = after
            body = self._request_json(f"/crm/v3/objects/{object_type}", params=params)
            for item in body.get("results", []):
                if not isinstance(item, Mapping):
                    continue
                object_id = str(item.get("id", ""))
                collected.append({
                    "event_id": f"hs-{object_type}-{object_id}" + (f":{item['updatedAt']}" if item.get("updatedAt") else ""),
                    "event_type": f"{singular_type}.created",
                    "object_type": singular_type,
                    "object_id": object_id,
                    "occurred_at": item.get("updatedAt") or item.get("createdAt"),
                    "properties": dict(item.get("properties") or {}),
                    "associations": dict(item.get("associations") or {}),
                })
            next_page = body.get("paging", {}).get("next", {})
            after = str(next_page.get("after")) if next_page.get("after") is not None else None
            if not after or not body.get("results"):
                break
        return collected, after

    def _attach_live_associations(self, events: list[RawEvent]) -> None:
        contacts = [str(item.get("object_id")) for item in events if item.get("object_type") == "contact"]
        deals = [str(item.get("object_id")) for item in events if item.get("object_type") == "deal"]
        company_links = self._fetch_association_map("contacts", "companies", contacts)
        deal_links = self._fetch_association_map("deals", "contacts", deals)
        for item in events:
            object_id = str(item.get("object_id", ""))
            if item.get("object_type") == "contact" and company_links.get(object_id):
                company_id = company_links[object_id][0]
                item["associations"] = {"associatedCompanyId": company_id}
                item["links"] = [{"target_source_id": company_id, "rel": "works_at", "target_type": "company"}]
            elif item.get("object_type") == "deal" and deal_links.get(object_id):
                contact_ids = deal_links[object_id]
                item["associations"] = {"contactIds": contact_ids}
                item["links"] = [{"target_source_id": target, "rel": "owned_by", "target_type": "contact"}
                                  for target in contact_ids]

    def _fetch_association_map(self, from_type: str, to_type: str, ids: list[str]) -> dict[str, list[str]]:
        if not ids:
            return {}
        body = self._request_json(f"/crm/v3/associations/{from_type}/{to_type}/batch/read",
                                  body={"inputs": [{"id": item} for item in ids]})
        output: dict[str, list[str]] = {}
        for row in body.get("results", []):
            if not isinstance(row, Mapping):
                continue
            source = row.get("from") or {}
            source_id = str(source.get("id") or row.get("fromObjectId") or "") if isinstance(source, Mapping) else ""
            targets = row.get("to") or row.get("toObjectIds") or []
            if isinstance(targets, Mapping):
                targets = [targets]
            values = [str(target.get("id")) if isinstance(target, Mapping) else str(target) for target in targets]
            if source_id and values:
                output[source_id] = values
        return output

    def _request_json(self, path: str, *, params: Mapping[str, Any] | None = None,
                      body: Mapping[str, Any] | None = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        for attempt in range(self.max_retries + 1):
            now = self.clock()
            self._prune_requests(now)
            if len(self._request_times) >= self.rate_limit:
                self._rate_limit_hits += 1
                raise RuntimeError("HubSpot rate limit exhausted")
            self._record_request(now)
            response = requests.request("POST" if body is not None else "GET", f"{self.base_url}{path}",
                                        headers=headers, params=params, json=body, timeout=30)
            status = int(getattr(response, "status_code", 200))
            if status == 429:
                self._rate_limit_hits += 1
                if attempt >= self.max_retries:
                    raise RuntimeError("HubSpot API rate limit after retries")
                try:
                    retry_after = float(response.headers.get("Retry-After", 0))
                except (AttributeError, TypeError, ValueError):
                    retry_after = 0.0
                if not 0 <= retry_after <= 60:
                    raise RuntimeError("HubSpot rate limit requires a later sync")
                self.sleep(max(retry_after, min(2.0 ** attempt, 30.0)) + random.uniform(0.0, 0.25))
                continue
            if status >= 400:
                self._error_count += 1
                response.raise_for_status()
                raise RuntimeError(f"HubSpot API returned HTTP {status}")
            payload = response.json()
            if not isinstance(payload, Mapping):
                raise RuntimeError("HubSpot API returned a non-object payload")
            return dict(payload)
        raise RuntimeError("HubSpot request exhausted retries")

    def _record_request(self, now: datetime) -> None:
        self._request_times.append(now)
        self._request_count += 1

    def _prune_requests(self, now: datetime) -> None:
        self._request_times = [stamp for stamp in self._request_times
                               if now - stamp < timedelta(seconds=self.rate_window_seconds)]

    def _cursor_offset(self, cursor: str) -> int:
        for index, item in enumerate(self._fixtures):
            if str(item.get("event_id", "")) == cursor:
                return index + 1
        return 0

    def normalize(self, raw_event: Mapping[str, Any]) -> NormalizedEvent:
        raw_object_type = str(raw_event.get("object_type", "")).casefold()
        object_type = {"contacts": "contact", "deals": "deal", "companies": "company"}.get(
            raw_object_type, raw_object_type
        )
        if object_type not in self._entity_types:
            self._error_count += 1
            raise ValueError(f"unsupported HubSpot object type: {object_type!r}")
        properties = dict(raw_event.get("properties") or {})
        associations = dict(raw_event.get("associations") or {})
        source_id = str(raw_event.get("object_id") or raw_event.get("id") or "")
        event_type = str(raw_event.get("event_type", f"{object_type}.updated"))
        change = dict(raw_event.get("change") or {})
        field = change.get("field") or raw_event.get("propertyName")
        old_value = change.get("old_value", raw_event.get("previousValue"))
        new_value = change.get("new_value", raw_event.get("propertyValue"))
        event_type_folded = event_type.casefold()
        normalized: NormalizedEvent = {
            "event_id": str(raw_event.get("event_id") or f"{object_type}:{source_id}"),
            "source": self.provider, "source_id": source_id, "object_type": object_type,
            "operation": event_type.split(".", 1)[-1], "entity_type": self._entity_types[object_type],
            "display_name": self._display_name(object_type, properties, raw_event),
            "email": str(properties.get("email", "")).strip() or None, "properties": properties,
            "associations": associations, "links": list(raw_event.get("links") or []),
            "occurred_at": raw_event.get("occurred_at"), "raw": dict(raw_event), "kind": "entity",
            "identity_fields_present": self._has_identity_fields(object_type, properties),
        }
        timeline_type = "created" if event_type.endswith(".created") else None
        if object_type == "contact" and (event_type_folded.endswith("property_changed")
                                          or event_type_folded.endswith("property_change")
                                          or field is not None):
            timeline_type = "property_changed"
        elif object_type == "deal" and (event_type_folded.endswith("stage_changed")
                                         or str(field).casefold() in {"stage", "dealstage"}):
            timeline_type = "stage_changed"
        elif change:
            timeline_type = "updated"
        if timeline_type:
            normalized["timeline"] = {
                "event_type": timeline_type, "source": self.provider, "source_id": source_id,
                "event_data": {"provider_event": event_type, "field": field, "old_value": old_value,
                                "new_value": new_value,
                                "stage": new_value if timeline_type == "stage_changed" else None,
                                "properties": properties}, "created_at": raw_event.get("occurred_at"),
            }
            if timeline_type != "created":
                normalized["kind"] = "timeline"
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
        self._prune_requests(self.clock())
        status = "rate_limited" if len(self._request_times) >= self.rate_limit else ("error" if self._last_error else "ok")
        return {"provider": self.provider, "mode": self.mode, "tier": self.tier, "status": status,
                "last_poll_at": self.isoformat(self._last_poll_at), "error_count": self._error_count,
                "last_error": self._last_error, "requests_in_window": len(self._request_times),
                "request_count": self._request_count, "rate_limit_hits": self._rate_limit_hits,
                "rate_limit": self.rate_limit, "rate_window_seconds": self.rate_window_seconds,
                "rate_limit_remaining": max(self.rate_limit - len(self._request_times), 0)}


HubSpotLiveAdapter = HubSpotMockAdapter
HubSpotAdapter = HubSpotMockAdapter
HubSpotConnector = HubSpotMockAdapter
