from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import patch

import pytest

from jm_hosted.connectors import CONNECTOR_REGISTRY
from jm_hosted.connectors.slack import (
    SlackAuthError,
    SlackConnector,
    SlackConnectorError,
)
from jm_hosted.connectors.slack_fixtures import SLACK_ENTITIES, SLACK_FIXTURES
from jm_hosted.connectors.worker import ConnectorWorker
from jm_hosted.main import create_app
from jm_hosted.routers.connectors import router as connector_router


class FakeResponse:
    def __init__(self, status_code: int = 200, body: dict[str, Any] | None = None,
                 headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}

    def json(self) -> dict[str, Any]:
        return self._body

    def raise_for_status(self) -> None:
        raise RuntimeError(f"HTTP {self.status_code}")


def test_fixture_set_is_deterministic_and_has_four_entities() -> None:
    assert len(SLACK_FIXTURES) == 15
    assert len(SLACK_ENTITIES) == 4
    assert SlackConnector().poll() == SlackConnector().poll()


def test_mock_mode_produces_fifteen_messages_without_credentials() -> None:
    connector = SlackConnector(mode="mock")
    messages = connector.poll()
    assert len(messages) == 15
    assert connector.health()["mode"] == "mock"


def test_all_four_event_types_are_classified() -> None:
    connector = SlackConnector(mode="mock")
    types = {connector.normalize(message)["event_type"] for message in SLACK_FIXTURES}
    assert types == {"decision_discussed", "approval_given", "escalation_raised", "status_update"}


def test_classification_is_case_insensitive_and_uses_keyword_precedence() -> None:
    connector = SlackConnector(mode="mock")
    assert connector.classify("APPROVED, but escalate the remaining risk") == "approval_given"
    assert connector.classify("go-ahead is recorded") == "decision_discussed"
    assert connector.classify("ordinary progress note") == "status_update"


def test_factor_extraction_parses_length_thread_reactions_and_replies() -> None:
    connector = SlackConnector(mode="mock")
    raw = next(message for message in SLACK_FIXTURES if message["thread_ts"])
    normalized = connector.normalize(raw)
    factors = normalized["factors"]
    assert factors["message_length"] == len(raw["text"])
    assert factors["has_thread"] is True
    assert factors["reaction_count"] == sum(item["count"] for item in raw["reactions"])
    assert factors["reply_count"] == raw["reply_count"]


def test_entity_hints_extract_slack_user_mentions() -> None:
    hints = SlackConnector(mode="mock").normalize(SLACK_FIXTURES[0])["entity_hints"]
    assert hints == [{"type": "user_mention", "value": "U002"}]


def test_channel_filtering_limits_mock_sync_to_configured_channels() -> None:
    messages = SlackConnector(mode="mock", channels=["C-GENERAL"]).poll()
    assert messages and {message["channel_id"] for message in messages} == {"C-GENERAL"}
    assert len(messages) < len(SLACK_FIXTURES)


def test_incremental_sync_uses_event_cursor_without_duplicates() -> None:
    connector = SlackConnector(mode="mock")
    first = connector.poll(limit=5)
    second = connector.poll(cursor=first[-1]["event_id"])
    assert len(first) == 5
    assert len(second) == 10
    assert not {item["event_id"] for item in first} & {item["event_id"] for item in second}


def test_live_history_fetch_normalizes_message_and_sends_bot_auth() -> None:
    response = FakeResponse(body={"ok": True, "messages": [{"channel": "C1", "user": "U1",
        "text": "Approved <@U2>", "ts": "1736067600.000000"}]})
    with patch("jm_hosted.connectors.slack.requests.get", return_value=response) as get:
        connector = SlackConnector(bot_token="xoxb-test", channels=["C1"])
        messages = connector.poll()
    assert connector.mode == "live"
    assert connector.normalize(messages[0])["event_type"] == "approval_given"
    assert get.call_args.kwargs["headers"]["Authorization"] == "Bearer xoxb-test"


def test_pagination_cursor_fetches_all_history_pages() -> None:
    page_one = FakeResponse(body={"ok": True, "messages": [{"channel": "C1", "ts": "1.0", "text": "one"}],
                                 "response_metadata": {"next_cursor": "page-2"}})
    page_two = FakeResponse(body={"ok": True, "messages": [{"channel": "C1", "ts": "2.0", "text": "two"}],
                                 "response_metadata": {"next_cursor": ""}})
    with patch("jm_hosted.connectors.slack.requests.get", side_effect=[page_one, page_two]) as get:
        messages = SlackConnector(bot_token="xoxb-test", channels=["C1"]).poll()
    assert [item["text"] for item in messages] == ["one", "two"]
    assert get.call_count == 2
    assert get.call_args_list[1].kwargs["params"]["cursor"] == "page-2"


def test_rate_limit_retry_after_is_honored() -> None:
    sleeps: list[float] = []
    limited = FakeResponse(status_code=429, headers={"Retry-After": "3"})
    success = FakeResponse(body={"ok": True, "messages": []})
    with patch("jm_hosted.connectors.slack.requests.get", side_effect=[limited, success]):
        connector = SlackConnector(bot_token="xoxb-test", channels=["C1"], sleep=sleeps.append)
        assert connector.poll() == []
    assert sleeps and sleeps[0] >= 3.0
    assert connector.health()["rate_limit_hits"] == 1


def test_expired_token_is_reported_as_auth_error() -> None:
    with patch("jm_hosted.connectors.slack.requests.get", return_value=FakeResponse(status_code=401)):
        with pytest.raises(SlackAuthError):
            SlackConnector(bot_token="expired", channels=["C1"]).poll()


def test_channel_not_found_isolated_and_reported_in_health() -> None:
    response = FakeResponse(body={"ok": False, "error": "channel_not_found"})
    with patch("jm_hosted.connectors.slack.requests.get", return_value=response):
        connector = SlackConnector(bot_token="xoxb-test", channels=["missing"])
        assert connector.poll() == []
    assert connector.health()["error_count"] >= 1


def test_deleted_messages_are_skipped_in_mock_poll() -> None:
    fixtures: list[dict[str, Any]] = [{"event_id": "deleted", "channel": "C1", "channel_id": "C1", "ts": "1.0",
                                      "text": "gone", "deleted": True},
                                     {"event_id": "live", "channel": "C1", "channel_id": "C1", "ts": "2.0",
                                      "text": "Status update"}]
    messages = SlackConnector(fixtures=fixtures, mode="mock").poll()
    assert [message["event_id"] for message in messages] == ["live"]


def test_worker_is_idempotent_for_slack_cursor_resync() -> None:
    worker = ConnectorWorker(SlackConnector(mode="mock"))
    worker.run_once()
    worker.run_once()
    assert worker.stats.processed == 15
    assert worker.stats.skipped_duplicates == 0
    assert len(worker.store.timeline) == 15


def test_slack_registry_and_router_routes_are_registered() -> None:
    assert CONNECTOR_REGISTRY["slack"] is SlackConnector
    paths = {getattr(route, "path", "") for route in connector_router.routes}
    assert "/connectors/slack/sync" in paths
    assert "/connectors/slack/status" in paths
    assert create_app(in_memory=True) is not None


def test_health_reports_poll_timestamp_and_message_count() -> None:
    connector = SlackConnector(mode="mock")
    connector.poll(limit=2)
    health = connector.health()
    assert health["last_poll_at"] is not None
    assert health["message_count"] == 2
    assert health["rate_limit_remaining"] == 50


def test_live_channel_backlogs_resume_independently() -> None:
    connector = SlackConnector(bot_token="test-only", channels=["A", "B"])
    replies: list[dict[str, Any]] = [
        {"messages": [{"ts": "10.0"}], "response_metadata": {"next_cursor": "older-A"}},
        {"messages": [{"ts": "2.0"}]},
        {"messages": [{"ts": "5.0"}]},
        {"messages": []},
        {"messages": []},
    ]
    with patch("jm_hosted.connectors.slack.requests.get",
               side_effect=[FakeResponse(body=reply) for reply in replies]) as get:
        worker = ConnectorWorker(connector, batch_size=1)
        for _ in range(4):
            worker.run_once()
    assert worker.stats.processed == 3
    params = [call.kwargs["params"] for call in get.call_args_list]
    assert [item["channel"] for item in params] == ["A", "B", "A", "B", "A"]
    assert "oldest" not in params[1]
    assert params[2]["cursor"] == "older-A"
    assert [item["oldest"] for item in params[3:]] == ["2.0", "10.0"]
