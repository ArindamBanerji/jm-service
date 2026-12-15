"""Deterministic Slack messages used by the offline connector mode."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import random
from typing import Any


FIXTURE_SEED = 42

SLACK_ENTITIES: tuple[dict[str, str], ...] = (
    {"id": "U001", "name": "Ada Lovelace", "email": "ada@example.com"},
    {"id": "U002", "name": "Grace Hopper", "email": "grace@example.com"},
    {"id": "U003", "name": "Alan Turing", "email": "alan@example.com"},
    {"id": "U004", "name": "Katherine Johnson", "email": "katherine@example.com"},
)


def build_fixture_messages() -> list[dict[str, Any]]:
    """Return 15 stable messages spanning the four supported classifications."""
    rng = random.Random(FIXTURE_SEED)
    start = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
    rows = [
        ("C-GENERAL", "general", "U001", "Please approve the launch checklist <@U002>"),
        ("C-GENERAL", "general", "U002", "Approved — LGTM. Go ahead with the release."),
        ("C-PROJECT", "project-alpha", "U003", "Escalate this blocked migration to the platform team."),
        ("C-PROJECT", "project-alpha", "U004", "Urgent: the deployment is blocked on credentials."),
        ("C-GENERAL", "general", "U001", "We decided to keep the existing approval window."),
        ("C-PROJECT", "project-alpha", "U002", "The decision is recorded; <@U003> owns the follow-up."),
        ("C-PROJECT", "project-alpha", "U003", "Status update: staging is healthy and the test is running."),
        ("C-GENERAL", "general", "U004", "Go-ahead received from finance; starting the work."),
        ("C-GENERAL", "general", "U002", "Status update: documentation is ready for review."),
        ("C-PROJECT", "project-alpha", "U001", "Approved after the final security check <@U004>."),
        ("C-PROJECT", "project-alpha", "U004", "Please escalate the vendor issue; it is still urgent."),
        ("C-GENERAL", "general", "U003", "Decision: use the smaller batch size for this run."),
        ("C-PROJECT", "project-alpha", "U002", "Status update: the owner is testing the rollback."),
        ("C-GENERAL", "general", "U001", "LGTM, approved for the next review step."),
        ("C-PROJECT", "project-alpha", "U003", "Status update: all checks are green."),
    ]
    messages: list[dict[str, Any]] = []
    root_ts: str | None = None
    for index, (channel_id, channel_name, user_id, text) in enumerate(rows, 1):
        timestamp = start + timedelta(minutes=index)
        ts = f"{timestamp.timestamp():.6f}"
        is_reply = index in {2, 6, 10, 14}
        if is_reply and root_ts is None:
            root_ts = f"{start.timestamp():.6f}"
        thread_ts = root_ts if is_reply else None
        reaction_count = rng.randint(0, 3)
        reactions = [{"name": "thumbsup", "count": reaction_count, "users": [user_id]}] if reaction_count else []
        reply_count = rng.randint(1, 3) if index in {1, 5, 9, 13} else 0
        messages.append({
            "event_id": f"slack-msg-{index:02d}", "type": "message",
            "channel": channel_id, "channel_id": channel_id, "channel_name": channel_name,
            "user": user_id, "text": text, "ts": ts, "thread_ts": thread_ts,
            "reply_count": reply_count, "reactions": reactions,
        })
    return messages


SLACK_FIXTURES = build_fixture_messages()

__all__ = ["FIXTURE_SEED", "SLACK_ENTITIES", "SLACK_FIXTURES", "build_fixture_messages"]
