from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from jm_hosted.connectors.google_calendar import GoogleCalendarConnector
from jm_hosted.main import create_app


def test_mock_mode_produces_ten_events(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_CALENDAR_CREDENTIALS", raising=False)
    connector = GoogleCalendarConnector()
    events = connector.poll()
    assert connector.mode == "mock"
    assert len(events) == 10
    assert len({event["id"] for event in events}) == 10


def test_event_normalization_maps_all_four_event_types() -> None:
    connector = GoogleCalendarConnector()
    normalized = [connector.normalize(event) for event in connector.poll()]
    assert {event["timeline"]["event_type"] for event in normalized} == {
        "meeting_scheduled", "meeting_completed", "meeting_cancelled", "meeting_rescheduled"
    }


def test_factor_extraction_parses_duration_attendees_and_recurrence() -> None:
    connector = GoogleCalendarConnector()
    normalized = connector.normalize(connector.poll(limit=1)[0])
    factors = normalized["factors"]
    assert factors["duration_minutes"] == 30.0
    assert factors["attendee_count"] == 2
    assert factors["recurrence"] is False
    assert factors["response_status"] == "accepted"


def test_entity_hints_extract_attendee_emails() -> None:
    connector = GoogleCalendarConnector()
    normalized = connector.normalize(connector.poll(limit=1)[0])
    assert {item["email"] for item in normalized["entity_hints"]} == {
        "ada@example.com", "calendar-owner@example.com"
    }
    assert normalized["entity_candidates"] == ["ada@example.com", "calendar-owner@example.com"]


def test_incremental_mock_sync_returns_only_new_events() -> None:
    connector = GoogleCalendarConnector()
    first = connector.poll(limit=5)
    second = connector.poll(limit=10)
    assert len(first) == 5
    assert len(second) == 5
    assert {event["id"] for event in first}.isdisjoint({event["id"] for event in second})
    assert connector.poll() == []


def test_rate_limit_respects_configured_quota() -> None:
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    connector = GoogleCalendarConnector(clock=lambda: now[0], rate_limit=1)
    assert len(connector.poll(limit=1)) == 1
    assert connector.poll(limit=1) == []
    assert connector.health()["rate_limit_hits"] == 1
    now[0] = now[0].replace(second=now[0].second + 1, minute=now[0].minute + 2)
    assert connector.health()["rate_limit_remaining"] == 1


def test_malformed_event_is_rejected() -> None:
    with pytest.raises(ValueError, match="no id"):
        GoogleCalendarConnector().normalize({"start": {"dateTime": "2026-01-01T09:00:00Z"},
                                              "end": {"dateTime": "2026-01-01T09:30:00Z"}})


def test_malformed_attendees_are_rejected() -> None:
    event = GoogleCalendarConnector().poll(limit=1)[0]
    event["attendees"] = {"email": "bad@example.com"}
    with pytest.raises(ValueError, match="attendees"):
        GoogleCalendarConnector().normalize(event)


class FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any], headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self) -> dict[str, Any]:
        return self._payload


def _live_connector(monkeypatch: pytest.MonkeyPatch) -> GoogleCalendarConnector:
    monkeypatch.setenv("GOOGLE_CALENDAR_ENCRYPTION_KEY", Fernet.generate_key().decode())
    return GoogleCalendarConnector(mode="live", credentials={
        "access_token": "expired", "refresh_token": "refresh-secret",
        "client_id": "client", "client_secret": "secret",
    })


def test_expired_access_token_refreshes_from_encrypted_refresh_token(monkeypatch: pytest.MonkeyPatch) -> None:
    connector = _live_connector(monkeypatch)
    responses = iter([FakeResponse(401, {}), FakeResponse(200, {"items": [], "nextSyncToken": "sync-1"})])
    monkeypatch.setattr("jm_hosted.connectors.google_calendar.requests.get", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr("jm_hosted.connectors.google_calendar.requests.post",
                        lambda *args, **kwargs: FakeResponse(200, {"access_token": "fresh-token"}))
    assert connector.poll() == []
    assert connector._access_token == "fresh-token"
    assert "refresh-secret" not in str(connector.connector_config)


def test_expired_refresh_token_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    connector = _live_connector(monkeypatch)
    monkeypatch.setattr("jm_hosted.connectors.google_calendar.requests.get",
                        lambda *args, **kwargs: FakeResponse(401, {}))
    monkeypatch.setattr("jm_hosted.connectors.google_calendar.requests.post",
                        lambda *args, **kwargs: FakeResponse(400, {"error": "invalid_grant"}))
    with pytest.raises(RuntimeError, match="refresh token expired"):
        connector.poll()


def test_google_api_error_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    connector = _live_connector(monkeypatch)
    monkeypatch.setattr("jm_hosted.connectors.google_calendar.requests.get",
                        lambda *args, **kwargs: FakeResponse(503, {}))
    with pytest.raises(RuntimeError, match="HTTP 503"):
        connector.poll()
    assert connector.health()["error_count"] == 1


def test_live_pagination_uses_page_token_and_sync_token(monkeypatch: pytest.MonkeyPatch) -> None:
    connector = _live_connector(monkeypatch)
    one = GoogleCalendarConnector().poll(limit=1)[0]
    calls: list[dict[str, Any]] = []
    payloads = iter([
        {"items": [one], "nextPageToken": "page-2"},
        {"items": [dict(one, id="gcal-page-2")], "nextSyncToken": "sync-2"},
    ])

    def fake_get(url: str, params: dict[str, Any], headers: dict[str, str], timeout: int) -> FakeResponse:
        calls.append(dict(params))
        return FakeResponse(200, next(payloads))

    monkeypatch.setattr("jm_hosted.connectors.google_calendar.requests.get", fake_get)
    connector._sync_token = "sync-1"
    events = connector.poll(limit=2)
    assert len(events) == 2
    assert calls[0]["syncToken"] == "sync-1"
    assert calls[1]["pageToken"] == "page-2"
    assert connector.health()["sync_token_configured"] is True


def test_google_calendar_router_sync_and_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_CALENDAR_CREDENTIALS", raising=False)
    with TestClient(create_app(in_memory=True)) as client:
        headers = {"X-API-Key": "demo-owner-a"}
        sync = client.post("/v1/connectors/google_calendar/sync", headers=headers)
        status = client.get("/v1/connectors/google_calendar/status", headers=headers)
    assert sync.status_code == 200
    assert sync.json()["processed"] == 10
    assert status.status_code == 200
    assert status.json()["event_count"] == 10


def test_event_time_uses_provider_timezone() -> None:
    local = {"dateTime": "2026-01-01T09:00:00", "timeZone": "Asia/Kolkata"}
    assert GoogleCalendarConnector._event_time(local, "start").isoformat() == "2026-01-01T03:30:00+00:00"


def test_live_all_day_revisions_and_cancellation_keep_the_meeting_identity() -> None:
    adapter = GoogleCalendarConnector(mode="mock")
    first = {"id": "meeting-a", "etag": "v1", "start": {"date": "2026-12-15"},
             "end": {"date": "2026-12-16"}}
    scheduled = adapter.normalize(first)
    revised = adapter.normalize({**first, "etag": "v2"})
    tombstone = adapter.normalize({"id": "meeting-a", "status": "cancelled"})
    assert scheduled["factors"]["duration_minutes"] == 1440
    assert scheduled["source_id"] == revised["source_id"] == tombstone["source_id"] == "meeting-a"
    assert len({event["event_id"] for event in (scheduled, revised, tombstone)}) == 3
    assert adapter.normalize(first)["event_id"] == scheduled["event_id"]
    assert tombstone["timeline"]["event_type"] == "meeting_cancelled"
    assert tombstone["occurred_at"] is None
