"""Slack Web API connector with a deterministic, credential-free fallback."""
from __future__ import annotations

import math
from jm_hosted.timing import unix_seconds

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
import random
import re
import time
from typing import Any

import requests

from .base import ConnectorBase, NormalizedEvent, RawEvent
from .slack_fixtures import SLACK_FIXTURES


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


class SlackConnectorError(RuntimeError):
    """Base error for provider responses that cannot be normalized safely."""


class SlackAuthError(SlackConnectorError):
    """The configured bot token is expired, revoked, or unauthorized."""


class SlackChannelNotFound(SlackConnectorError):
    """A configured channel no longer exists or is inaccessible."""


@dataclass(frozen=True)
class _ChannelPosition:
    oldest: str | None = None
    page: str | None = None
    newest: str | None = None


class SlackConnector(ConnectorBase):
    """Poll and normalize Slack messages without importing the Slack SDK."""

    provider = "slack"
    rate_window_seconds = 60
    default_rate_limit = 50
    _mention_pattern = re.compile(r"<@([A-Z0-9]+)>|(?<![\w])@([A-Za-z0-9_.-]+)")

    def __init__(self, fixtures: Sequence[Mapping[str, Any]] | None = None, *,
                 config: Mapping[str, Any] | None = None, bot_token: str | None = None,
                 channels: Sequence[str] | None = None, mode: str | None = None,
                 base_url: str = "https://slack.com/api", clock: Callable[[], datetime] = _utc_now,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = 3,
                 rate_limit: int = default_rate_limit) -> None:
        settings = dict(config or {})
        token_value = bot_token or settings.get("SLACK_BOT_TOKEN") or settings.get("bot_token")
        token = str(token_value or os.environ.get("SLACK_BOT_TOKEN", ""))
        requested_mode = mode or ("live" if token else "mock")
        if requested_mode not in {"mock", "live"}:
            raise ValueError("mode must be 'mock' or 'live'")
        self.mode = "live" if requested_mode == "live" and token else "mock"
        self.bot_token = token if self.mode == "live" else ""
        configured_channels = channels if channels is not None else settings.get("channels")
        if configured_channels is None:
            configured_channels = settings.get("SLACK_CHANNELS") or os.environ.get("SLACK_CHANNELS", "")
        if isinstance(configured_channels, str):
            configured_channels = [item.strip() for item in configured_channels.split(",") if item.strip()]
        self.channels = tuple(str(item) for item in (configured_channels or ()))
        self.base_url = base_url.rstrip("/")
        self.clock, self.sleep = clock, sleep
        self.max_retries, self.rate_limit = max(0, max_retries), max(1, int(rate_limit))
        self._fixtures = [dict(item) for item in (fixtures if fixtures is not None else SLACK_FIXTURES)]
        self._request_times: list[datetime] = []
        self._request_count = self._rate_limit_hits = self._error_count = self._deleted_count = self._message_count = 0
        self._last_poll_at: datetime | None = None
        self._last_error: str | None = None
        self._last_cursor: str | None = None
        self._positions: dict[str, _ChannelPosition] = {}
        self._next_channel = 0

    def poll(self, *, cursor: str | None = None, limit: int = 100) -> list[RawEvent]:
        if limit < 1:
            return []
        self._last_poll_at = self.clock()
        try:
            messages = self._poll_mock(cursor=cursor, limit=limit) if self.mode == "mock" else self._poll_live(cursor=cursor, limit=limit)
            self._message_count += len(messages)
            self._last_error = None
            if messages:
                self._last_cursor = self._event_id(messages[-1])
            return messages
        except SlackAuthError:
            self._error_count += 1
            self._last_error = "Slack bot token expired or unauthorized"
            raise
        except SlackConnectorError as exc:
            self._error_count += 1
            self._last_error = str(exc)
            raise

    def _poll_mock(self, *, cursor: str | None, limit: int) -> list[RawEvent]:
        selected = [item for item in self._fixtures if self._channel_selected(item)]
        start = self._cursor_index(selected, cursor)
        return [dict(item) for item in selected[start:] if not self._is_deleted(item)][:limit]

    def _poll_live(self, *, cursor: str | None, limit: int) -> list[RawEvent]:
        if not self.channels:
            return []
        collected: list[RawEvent] = []
        positions = self._positions.copy()
        next_channel = self._next_channel
        for _ in self.channels:
            channel = self.channels[next_channel]
            next_channel = (next_channel + 1) % len(self.channels)
            # Legacy cursors identify one channel. A global timestamp can skip another channel's backlog.
            default = _ChannelPosition(self._cursor_timestamp(cursor)
                                       if cursor and cursor.startswith(f"slack:{channel}:") else None)
            try:
                rows, positions[channel] = self._fetch_channel(
                    channel, position=positions.get(channel, default), limit=limit - len(collected))
                collected.extend(rows)
            except SlackChannelNotFound as exc:
                self._error_count += 1
                self._last_error = str(exc)
                continue
            if len(collected) >= limit:
                break
        self._positions = positions
        self._next_channel = next_channel
        collected.sort(key=lambda item: self._timestamp_value(item.get("ts")))
        return collected[:limit]

    def _fetch_channel(self, channel: str, *, position: _ChannelPosition,
                       limit: int) -> tuple[list[RawEvent], _ChannelPosition]:
        page_cursor, oldest, newest = position.page, position.oldest, position.newest
        collected: list[RawEvent] = []
        seen: set[str] = set()
        for _ in range(10):  # Also bound pages containing only filtered events.
            params: dict[str, Any] = {"channel": channel, "limit": min(200, limit - len(collected))}
            if page_cursor:
                params["cursor"] = page_cursor
            if oldest is not None:
                params["oldest"], params["inclusive"] = oldest, False
            payload = self._request_json("/conversations.history", params=params)
            messages = payload.get("messages") or []
            if not isinstance(messages, list):
                raise SlackConnectorError("Slack history response had invalid messages")
            for message in messages:
                if isinstance(message, Mapping) and self._timestamp_value(message.get("ts")) > self._timestamp_value(newest):
                    newest = str(message["ts"])
                if not isinstance(message, Mapping) or self._is_deleted(message):
                    if isinstance(message, Mapping) and self._is_deleted(message):
                        self._deleted_count += 1
                    continue
                raw = dict(message)
                raw.setdefault("channel_id", channel)
                raw.setdefault("channel", channel)
                raw.setdefault("event_id", self._event_id(raw))
                event_id = str(raw["event_id"])
                if event_id not in seen:
                    collected.append(raw)
                    seen.add(event_id)
                    if len(collected) >= limit:
                        break
            next_cursor = payload.get("response_metadata", {}).get("next_cursor", "")
            page_cursor = str(next_cursor) if next_cursor else None
            if not page_cursor:
                return collected, _ChannelPosition(newest or oldest)
            if len(collected) >= limit:
                break
        return collected, _ChannelPosition(oldest, page_cursor, newest)

    def _request_json(self, path: str, *, params: Mapping[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.bot_token}", "Accept": "application/json"}
        for attempt in range(self.max_retries + 1):
            self._respect_local_limit()
            self._record_request(self.clock())
            response = requests.get(f"{self.base_url}{path}", headers=headers, params=dict(params), timeout=30)
            status = int(getattr(response, "status_code", 200))
            if status == 429:
                self._rate_limit_hits += 1
                if attempt >= self.max_retries:
                    raise SlackConnectorError("Slack API rate limit after retries")
                wait = self._retry_after(response)
                if not 0 <= wait <= 60:
                    raise SlackConnectorError("Slack rate limit requires a later sync")
                self.sleep(wait + random.uniform(0.0, 0.25))
                continue
            if status in {401, 403}:
                raise SlackAuthError("Slack bot token expired or unauthorized")
            if status == 404:
                raise SlackChannelNotFound("Slack channel not found")
            if status >= 400:
                self._error_count += 1
                response.raise_for_status()
                raise SlackConnectorError(f"Slack API returned HTTP {status}")
            payload = response.json()
            if not isinstance(payload, Mapping):
                raise SlackConnectorError("Slack API returned a non-object payload")
            body = dict(payload)
            if body.get("ok") is False:
                error = str(body.get("error", "unknown_error"))
                if error in {"invalid_auth", "token_revoked", "account_inactive", "not_authed"}:
                    raise SlackAuthError(error)
                if error in {"channel_not_found", "is_archived", "not_in_channel"}:
                    raise SlackChannelNotFound(error)
                raise SlackConnectorError("Slack provider rejected the history request")
            return body
        raise SlackConnectorError("Slack request exhausted retries")

    def normalize(self, raw_event: Mapping[str, Any]) -> NormalizedEvent:
        channel_id = str(raw_event.get("channel_id") or raw_event.get("channel") or "")
        if not channel_id:
            raise ValueError("Slack messages require a channel")
        text = str(raw_event.get("text") or "")
        event_type = self.classify(text)
        ts = str(raw_event.get("ts") or raw_event.get("timestamp") or "")
        event_id = str(raw_event.get("event_id") or self._event_id(raw_event))
        thread_ts = raw_event.get("thread_ts")
        reactions = raw_event.get("reactions") or []
        reaction_count = int(raw_event.get("reaction_count") or sum(int(item.get("count", 0)) for item in reactions if isinstance(item, Mapping)))
        reply_count = int(raw_event.get("reply_count") or 0)
        factors = {"message_length": len(text), "has_thread": bool(thread_ts or reply_count),
                   "reaction_count": reaction_count, "reply_count": reply_count}
        mentions = self.extract_entity_hints(text)
        channel_name = str(raw_event.get("channel_name") or channel_id)
        normalized: NormalizedEvent = {
            "event_id": event_id, "source": self.provider, "source_id": channel_id,
            "object_type": "message", "operation": "delete" if self._is_deleted(raw_event) else "upsert",
            "entity_type": "channel", "display_name": channel_name,
            "properties": {"text": text, "user_id": str(raw_event.get("user") or ""), **factors},
            "factors": factors, "entity_hints": mentions,
            "context": {"channel_id": channel_id, "channel_name": channel_name, "thread_ts": thread_ts},
            "occurred_at": self._timestamp_iso(ts), "raw": dict(raw_event), "kind": "timeline",
            "identity_fields_present": True, "event_type": event_type,
        }
        normalized["timeline"] = {
            "event_id": event_id, "event_type": event_type, "source": self.provider,
            "source_id": event_id, "entity_id": channel_id, "created_at": self._timestamp_iso(ts),
            "event_data": {"channel_name": channel_name, "user_id": str(raw_event.get("user") or ""),
                           "entity_hints": mentions, "factors": factors, "thread_ts": thread_ts},
        }
        return normalized

    @classmethod
    def classify(cls, text: str) -> str:
        folded = text.casefold()
        if re.search(r"\b(?:approve|approved|lgtm)\b", folded):
            return "approval_given"
        if re.search(r"\b(?:escalate|urgent|blocked)\b", folded):
            return "escalation_raised"
        if re.search(r"\b(?:decided|decision|go[- ]ahead)\b", folded):
            return "decision_discussed"
        return "status_update"

    @classmethod
    def extract_entity_hints(cls, text: str) -> list[dict[str, str]]:
        hints: list[dict[str, str]] = []
        for match in cls._mention_pattern.finditer(text):
            value = match.group(1) or match.group(2) or ""
            if value and not any(item["value"] == value for item in hints):
                hints.append({"type": "user_mention", "value": value})
        return hints

    def health(self) -> dict[str, Any]:
        self._prune_requests(self.clock())
        status = "rate_limited" if len(self._request_times) >= self.rate_limit else ("error" if self._last_error else "ok")
        return {"provider": self.provider, "mode": self.mode, "status": status,
                "last_poll_at": self.isoformat(self._last_poll_at), "last_cursor": self._last_cursor,
                "message_count": self._message_count, "deleted_message_count": self._deleted_count,
                "error_count": self._error_count, "last_error": self._last_error,
                "requests_in_window": len(self._request_times), "request_count": self._request_count,
                "rate_limit_hits": self._rate_limit_hits, "rate_limit": self.rate_limit,
                "rate_window_seconds": self.rate_window_seconds,
                "rate_limit_remaining": max(self.rate_limit - len(self._request_times), 0),
                "channels": list(self.channels)}

    def _respect_local_limit(self) -> None:
        now = self.clock()
        self._prune_requests(now)
        if len(self._request_times) < self.rate_limit:
            return
        self._rate_limit_hits += 1
        wait = max((self._request_times[0] + timedelta(seconds=self.rate_window_seconds) - now).total_seconds(), 0.0)
        self.sleep(wait)
        if self._request_times:
            self._request_times.pop(0)

    def _record_request(self, now: datetime) -> None:
        self._request_times.append(now)
        self._request_count += 1

    def _prune_requests(self, now: datetime) -> None:
        self._request_times = [stamp for stamp in self._request_times if now - stamp < timedelta(seconds=self.rate_window_seconds)]

    def _channel_selected(self, message: Mapping[str, Any]) -> bool:
        if not self.channels:
            return True
        return str(message.get("channel_id") or message.get("channel") or "") in self.channels or str(message.get("channel_name") or "") in self.channels

    @staticmethod
    def _is_deleted(message: Mapping[str, Any]) -> bool:
        return bool(message.get("deleted")) or str(message.get("subtype", "")) == "message_deleted"

    @staticmethod
    def _cursor_index(messages: Sequence[Mapping[str, Any]], cursor: str | None) -> int:
        if not cursor:
            return 0
        for index, message in enumerate(messages):
            if str(message.get("event_id") or SlackConnector._event_id(message)) == cursor:
                return index + 1
        cursor_ts = SlackConnector._timestamp_value(cursor)
        return sum(1 for message in messages if SlackConnector._timestamp_value(message.get("ts")) <= cursor_ts) if cursor_ts else 0

    @staticmethod
    def _event_id(message: Mapping[str, Any]) -> str:
        event_id = message.get("event_id") or message.get("client_msg_id")
        return str(event_id) if event_id else f"slack:{message.get('channel_id') or message.get('channel')}:{message.get('ts')}"

    @staticmethod
    def _timestamp_value(value: Any) -> float:
        try:
            numeric = float(value)
            return numeric if math.isfinite(numeric) else 0.0
        except (TypeError, ValueError, OverflowError):
            return 0.0

    @classmethod
    def _cursor_timestamp(cls, cursor: str | None) -> str | None:
        if not cursor:
            return None
        value = cursor.rsplit(":", 1)[-1]
        return value if cls._timestamp_value(value) else None

    @classmethod
    def _timestamp_iso(cls, value: str) -> str | None:
        numeric = cls._timestamp_value(value)
        try:
            return unix_seconds(numeric).isoformat() if numeric else None
        except ValueError:
            return None

    @staticmethod
    def _retry_after(response: Any) -> float:
        try:
            return max(float(response.headers.get("Retry-After", 1)), 0.0)
        except (AttributeError, TypeError, ValueError):
            return 1.0


__all__ = ["SlackAuthError", "SlackChannelNotFound", "SlackConnector", "SlackConnectorError"]
