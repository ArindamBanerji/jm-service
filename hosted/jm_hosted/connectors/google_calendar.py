"""Google Calendar connector with encrypted OAuth credentials and fixtures."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
import requests

from .base import ConnectorBase, NormalizedEvent, RawEvent
from .google_calendar_fixtures import default_calendar_fixtures


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


class GoogleCalendarConnector(ConnectorBase):
    """Poll and normalize Google Calendar events for one tenant."""

    provider = "google_calendar"
    rate_window_seconds = 100
    token_url = "https://oauth2.googleapis.com/token"
    calendar_url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
    event_types = {"meeting_scheduled", "meeting_completed", "meeting_cancelled", "meeting_rescheduled"}

    def __init__(
        self,
        fixtures: Sequence[Mapping[str, Any]] | None = None,
        *,
        mode: str | None = None,
        credentials: Mapping[str, Any] | None = None,
        calendar_id: str = "primary",
        clock: Callable[[], datetime] = _utc_now,
        rate_limit: int = 100,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 1,
    ) -> None:
        if rate_limit < 1:
            raise ValueError("rate_limit must be positive")
        self.clock = clock
        self.sleep = sleep
        self.rate_limit = rate_limit
        self.max_retries = max(0, max_retries)
        self.calendar_id = calendar_id
        self._fixtures = [dict(item) for item in (fixtures or default_calendar_fixtures())]
        self._offset = 0
        self._request_times: list[datetime] = []
        self._request_count = 0
        self._rate_limit_hits = 0
        self._error_count = 0
        self._last_error: str | None = None
        self._last_poll_at: datetime | None = None
        self._next_page_token: str | None = None
        self._sync_token: str | None = None
        self._access_token: str | None = None
        self._client_id = ""
        self._client_secret = ""
        self.connector_config: dict[str, Any] = {"provider": self.provider, "calendar_id": calendar_id}
        if mode == "mock":
            self.mode = "mock"
            return
        loaded = dict(credentials or self._load_credentials())
        self.mode = self._select_mode(mode, loaded)
        self._configure_credentials(loaded)

    @staticmethod
    def _load_credentials() -> dict[str, Any]:
        value = os.environ.get("GOOGLE_CALENDAR_CREDENTIALS", "")
        if not value:
            return {}
        raw = value if value.lstrip().startswith("{") else Path(value).read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, Mapping):
            raise ValueError("GOOGLE_CALENDAR_CREDENTIALS must contain a JSON object")
        if isinstance(parsed.get("installed"), Mapping):
            parsed = parsed["installed"]
        return dict(parsed)

    @staticmethod
    def _select_mode(requested: str | None, credentials: Mapping[str, Any]) -> str:
        has_credentials = bool(credentials or os.environ.get("GOOGLE_CALENDAR_ACCESS_TOKEN"))
        selected = requested or ("live" if has_credentials else "mock")
        if selected not in {"mock", "live"}:
            raise ValueError("mode must be 'mock' or 'live'")
        if selected == "live" and not has_credentials:
            raise ValueError("live mode requires Google Calendar credentials")
        return selected

    def _configure_credentials(self, credentials: Mapping[str, Any]) -> None:
        self._access_token = str(credentials.get("access_token") or os.environ.get("GOOGLE_CALENDAR_ACCESS_TOKEN") or "") or None
        self._client_id = str(credentials.get("client_id") or os.environ.get("GOOGLE_CALENDAR_CLIENT_ID") or "")
        self._client_secret = str(credentials.get("client_secret") or os.environ.get("GOOGLE_CALENDAR_CLIENT_SECRET") or "")
        refresh_token = str(credentials.get("refresh_token") or os.environ.get("GOOGLE_CALENDAR_REFRESH_TOKEN") or "")
        if refresh_token:
            self.connector_config["refresh_token_ciphertext"] = self._encrypt_refresh_token(refresh_token)
        if self._access_token:
            self.connector_config["access_token_configured"] = True

    def _fernet(self) -> Fernet:
        key = os.environ.get("GOOGLE_CALENDAR_ENCRYPTION_KEY") or os.environ.get("HOOK_ENCRYPTION_KEY")
        if not key:
            raise ValueError("Google Calendar refresh-token encryption key is unavailable")
        try:
            return Fernet(key.encode())
        except (ValueError, TypeError) as exc:
            raise ValueError("Google Calendar encryption key is invalid") from exc

    def _encrypt_refresh_token(self, refresh_token: str) -> str:
        return self._fernet().encrypt(refresh_token.encode()).decode()

    def _decrypt_refresh_token(self) -> str:
        ciphertext = self.connector_config.get("refresh_token_ciphertext")
        if not isinstance(ciphertext, str):
            raise RuntimeError("Google Calendar refresh token is not configured")
        try:
            return self._fernet().decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise RuntimeError("Google Calendar refresh token ciphertext is invalid") from exc

    def poll(self, *, cursor: str | None = None, limit: int = 100) -> list[RawEvent]:
        if limit < 1:
            return []
        if self.mode == "mock":
            return self._poll_mock(cursor, limit)
        return self._poll_live(cursor, limit)

    def _poll_mock(self, cursor: str | None, limit: int) -> list[RawEvent]:
        now = self.clock()
        self._prune_requests(now)
        if len(self._request_times) >= self.rate_limit:
            self._rate_limit_hits += 1
            self._last_error = "Google Calendar rate limit exceeded"
            self._last_poll_at = now
            return []
        self._record_request(now)
        self._last_poll_at = now
        self._last_error = None
        start = self._offset if cursor is None else self._cursor_offset(cursor)
        batch = self.bounded_batch(self._fixtures[start:], limit)
        self._offset = start + len(batch)
        return batch

    def _poll_live(self, cursor: str | None, limit: int) -> list[RawEvent]:
        events: list[RawEvent] = []
        page_token = self._next_page_token
        sync_token = cursor.removeprefix("sync:") if cursor and cursor.startswith("sync:") else self._sync_token
        try:
            while len(events) < limit:
                params: dict[str, Any] = {"singleEvents": True, "showDeleted": True,
                                          "maxResults": min(2500, limit - len(events))}
                if page_token:
                    params["pageToken"] = page_token
                if sync_token:
                    params["syncToken"] = sync_token
                body = self._request_json(params)
                rows = body.get("items", [])
                if not isinstance(rows, list):
                    raise ValueError("Google Calendar items must be a list")
                events.extend(dict(row) for row in rows if isinstance(row, Mapping))
                page_token = str(body.get("nextPageToken")) if body.get("nextPageToken") else None
                if page_token:
                    continue
                self._sync_token = str(body.get("nextSyncToken")) if body.get("nextSyncToken") else self._sync_token
                break
        except RuntimeError as exc:
            if "sync token expired" in str(exc).lower() and sync_token:
                self._sync_token = None
                self._next_page_token = None
                return self._poll_live(None, limit)
            self._error_count += 1
            self._last_error = str(exc)
            raise
        self._next_page_token = page_token
        self._last_poll_at = self.clock()
        self._last_error = None
        return events[:limit]

    def _request_json(self, params: Mapping[str, Any]) -> dict[str, Any]:
        for attempt in range(self.max_retries + 1):
            now = self.clock()
            self._prune_requests(now)
            if len(self._request_times) >= self.rate_limit:
                self._rate_limit_hits += 1
                raise RuntimeError("Google Calendar rate limit exhausted")
            self._record_request(now)
            response = requests.get(self.calendar_url, params=dict(params), headers=self._headers(), timeout=30)
            status = int(getattr(response, "status_code", 200))
            if status == 401 and attempt < self.max_retries and self.connector_config.get("refresh_token_ciphertext"):
                self._refresh_access_token()
                continue
            if status == 410:
                raise RuntimeError("Google Calendar sync token expired")
            if status == 429 and attempt < self.max_retries:
                try:
                    wait = float(response.headers.get("Retry-After", 1))
                except (TypeError, ValueError):
                    wait = 1.0
                if not 0 <= wait <= 60:
                    raise RuntimeError("Google Calendar rate limit requires a later sync")
                self.sleep(wait)
                continue
            if status >= 400:
                raise RuntimeError(f"Google Calendar API returned HTTP {status}")
            payload = response.json()
            if not isinstance(payload, Mapping):
                raise ValueError("Google Calendar API returned a non-object payload")
            return dict(payload)
        raise RuntimeError("Google Calendar request exhausted retries")

    def _headers(self) -> dict[str, str]:
        if not self._access_token:
            self._refresh_access_token()
        return {"Authorization": f"Bearer {self._access_token}", "Accept": "application/json"}

    def _refresh_access_token(self) -> None:
        response = requests.post(self.token_url, data={
            "client_id": self._client_id, "client_secret": self._client_secret,
            "refresh_token": self._decrypt_refresh_token(), "grant_type": "refresh_token",
        }, timeout=30)
        status = int(getattr(response, "status_code", 200))
        if status >= 400:
            if status in {400, 401}:
                raise RuntimeError("Google Calendar refresh token expired")
            raise RuntimeError(f"Google OAuth token endpoint returned HTTP {status}")
        payload = response.json()
        token = payload.get("access_token") if isinstance(payload, Mapping) else None
        if not token:
            raise RuntimeError("Google OAuth token response has no access token")
        self._access_token = str(token)

    def _record_request(self, now: datetime) -> None:
        self._request_times.append(now)
        self._request_count += 1

    def _prune_requests(self, now: datetime) -> None:
        self._request_times = [stamp for stamp in self._request_times
                               if now - stamp < timedelta(seconds=self.rate_window_seconds)]

    def _cursor_offset(self, cursor: str) -> int:
        for index, item in enumerate(self._fixtures):
            if str(item.get("event_id") or item.get("id")) == cursor:
                return index + 1
        return 0

    def normalize(self, raw_event: Mapping[str, Any]) -> NormalizedEvent:
        source_id = str(raw_event.get("event_id") or raw_event.get("id") or "")
        if not source_id:
            self._error_count += 1
            raise ValueError("Google Calendar event has no id")
        revision = raw_event.get("etag") or raw_event.get("updated")
        cancelled = raw_event.get("status") == "cancelled"
        if cancelled and not revision:
            revision = "cancelled"
        event_id = f"{source_id}:{revision}" if revision and not raw_event.get("event_id") else source_id
        if cancelled and (not raw_event.get("start") or not raw_event.get("end")):
            when = raw_event.get("updated")
            return {"event_id": event_id, "source": self.provider, "source_id": source_id,
                    "object_type": "meeting", "operation": "cancelled", "entity_type": "meeting",
                    "display_name": source_id, "properties": {"status": "cancelled"}, "factors": {},
                    "entity_hints": [], "occurred_at": when, "raw": dict(raw_event), "kind": "timeline",
                    "identity_fields_present": False, "timeline": {"event_id": event_id,
                    "event_type": "meeting_cancelled", "source": self.provider, "source_id": source_id,
                    "created_at": when, "event_data": {"provider_status": "cancelled"}}}
        start = self._event_time(raw_event.get("start"), "start")
        end = self._event_time(raw_event.get("end"), "end")
        if end < start:
            raise ValueError("Google Calendar event ends before it starts")
        attendees = self._attendees(raw_event.get("attendees"))
        event_type = self._event_type(raw_event, end)
        factors = {
            "duration_minutes": round((end - start).total_seconds() / 60, 2),
            "attendee_count": len(attendees),
            "recurrence": bool(raw_event.get("recurrence") or raw_event.get("recurringEventId")),
            "response_status": str(attendees[0].get("responseStatus") or "needsAction") if attendees else "needsAction",
        }
        hints = [{"email": str(item["email"]), "display_name": item.get("displayName"), "entity_type": "person"}
                 for item in attendees]
        properties = {"summary": str(raw_event.get("summary") or source_id), "factors": factors,
                      "attendees": hints, "status": raw_event.get("status")}
        return {
            "event_id": event_id, "source": self.provider, "source_id": source_id,
            "object_type": "meeting", "operation": event_type.removeprefix("meeting_"),
            "entity_type": "meeting", "display_name": str(raw_event.get("summary") or source_id),
            "email": None, "properties": properties, "associations": {}, "links": [],
            "entity_hints": hints, "entity_candidates": [item["email"] for item in attendees],
            "factors": factors, "occurred_at": start.isoformat(), "raw": dict(raw_event),
            "kind": "timeline", "identity_fields_present": True,
            "timeline": {"event_id": event_id, "event_type": event_type, "source": self.provider,
                          "source_id": source_id, "entity_type": "meeting", "created_at": start.isoformat(),
                          "event_data": {"start": start.isoformat(), "end": end.isoformat(), "factors": factors,
                                         "entity_hints": hints, "provider_status": raw_event.get("status")}},
        }

    def _event_type(self, raw_event: Mapping[str, Any], end: datetime) -> str:
        explicit = str(raw_event.get("event_type") or "")
        if explicit in self.event_types:
            return explicit
        if str(raw_event.get("status") or "").casefold() == "cancelled":
            return "meeting_cancelled"
        if raw_event.get("rescheduled") or raw_event.get("previous_start"):
            return "meeting_rescheduled"
        now = self.clock()
        # 5-min tolerance for clock skew between Google Calendar API and JM server
        return "meeting_completed" if end + timedelta(minutes=5) < now else "meeting_scheduled"

    @staticmethod
    def _event_time(value: Any, field: str) -> datetime:
        candidate = (value.get("dateTime") or value.get("date")) if isinstance(value, Mapping) else value
        if not isinstance(candidate, str):
            raise ValueError(f"Google Calendar event has no {field} timestamp")
        try:
            parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"Google Calendar {field} timestamp is invalid") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _attendees(value: Any) -> list[dict[str, Any]]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("Google Calendar attendees must be a list")
        output: list[dict[str, Any]] = []
        seen: set[str] = set()
        for attendee in value:
            if not isinstance(attendee, Mapping) or not str(attendee.get("email") or "").strip():
                continue
            email = str(attendee["email"]).strip().casefold()
            if email not in seen:
                seen.add(email)
                output.append({"email": email, "displayName": attendee.get("displayName"),
                               "responseStatus": attendee.get("responseStatus", "needsAction")})
        return output

    def health(self) -> dict[str, Any]:
        self._prune_requests(self.clock())
        status = "rate_limited" if len(self._request_times) >= self.rate_limit else ("error" if self._last_error else "ok")
        return {"provider": self.provider, "mode": self.mode, "status": status,
                "last_poll_at": self.isoformat(self._last_poll_at), "error_count": self._error_count,
                "last_error": self._last_error, "requests_in_window": len(self._request_times),
                "request_count": self._request_count, "rate_limit_hits": self._rate_limit_hits,
                "rate_limit": self.rate_limit, "rate_window_seconds": self.rate_window_seconds,
                "rate_limit_remaining": max(self.rate_limit - len(self._request_times), 0),
                "sync_token_configured": self._sync_token is not None,
                "next_page_pending": self._next_page_token is not None,
                "refresh_token_encrypted": "refresh_token_ciphertext" in self.connector_config}
