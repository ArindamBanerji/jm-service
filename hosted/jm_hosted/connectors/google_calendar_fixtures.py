"""Deterministic Google Calendar events used by the connector mock mode."""
from __future__ import annotations

from typing import Any


def default_calendar_fixtures() -> list[dict[str, Any]]:
    """Return ten stable events for three recurring meeting partners.

    The fixture contract is intentionally close to the Google Calendar event
    payload.  Its ordering is the incremental-sync ordering and its values
    are fixed from seed 42.
    """
    partners = {
        "partner-a": {"email": "ada@example.com", "name": "Ada Lovelace"},
        "partner-b": {"email": "grace@example.com", "name": "Grace Hopper"},
        "partner-c": {"email": "alan@example.com", "name": "Alan Turing"},
    }
    rows: list[dict[str, Any]] = []
    definitions = [
        ("001", "scheduled", "2026-01-05T09:00:00+00:00", 30, "partner-a", False, "accepted"),
        ("002", "completed", "2026-01-06T10:00:00+00:00", 45, "partner-b", True, "accepted"),
        ("003", "cancelled", "2026-01-07T11:00:00+00:00", 30, "partner-c", False, "declined"),
        ("004", "rescheduled", "2026-01-08T12:00:00+00:00", 60, "partner-a", True, "tentative"),
        ("005", "completed", "2026-01-09T13:00:00+00:00", 30, "partner-b", False, "accepted"),
        ("006", "scheduled", "2026-01-12T09:30:00+00:00", 45, "partner-c", True, "accepted"),
        ("007", "cancelled", "2026-01-13T14:00:00+00:00", 30, "partner-a", False, "declined"),
        ("008", "rescheduled", "2026-01-14T15:00:00+00:00", 60, "partner-b", True, "accepted"),
        ("009", "completed", "2026-01-15T16:00:00+00:00", 45, "partner-c", False, "accepted"),
        ("010", "scheduled", "2026-01-16T17:00:00+00:00", 30, "partner-a", True, "needsAction"),
    ]
    for number, event_type, start, duration, partner_id, recurring, response_status in definitions:
        partner = partners[partner_id]
        hour = int(start[11:13])
        minute = int(start[14:16])
        end_hour = hour + (minute + duration) // 60
        end_minute = (minute + duration) % 60
        end = f"{start[:11]}{end_hour:02d}:{end_minute:02d}:00+00:00"
        rows.append({
            "id": f"gcal-event-{number}",
            "event_id": f"gcal-event-{number}",
            "event_type": f"meeting_{event_type}",
            "summary": f"Partner sync {number}",
            "status": "cancelled" if event_type == "cancelled" else "confirmed",
            "start": {"dateTime": start},
            "end": {"dateTime": end},
            "attendees": [
                {"email": partner["email"], "displayName": partner["name"], "responseStatus": response_status},
                {"email": "calendar-owner@example.com", "displayName": "Calendar Owner", "responseStatus": "accepted"},
            ],
            "recurrence": ["RRULE:FREQ=WEEKLY"] if recurring else [],
            "recurringEventId": f"gcal-recurring-{partner_id}" if recurring else None,
            "organizer": {"email": "calendar-owner@example.com"},
            "sequence": 2 if event_type == "rescheduled" else 0,
        })
    return rows
