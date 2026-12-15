from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from jm_hosted.connectors.hubspot import HubSpotMockAdapter
from jm_hosted.connectors.resolution import ResolutionPipeline, normalized_levenshtein
from jm_hosted.connectors.worker import ConnectorWorker
from jm_hosted.main import create_app


class FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200, headers: dict[str, str] | None = None) -> None:
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self) -> dict:
        return self.payload

    def raise_for_status(self) -> None:
        raise RuntimeError(f"HTTP {self.status_code}")


def live_event_responses(*, contacts: list[dict], deals: list[dict] | None = None,
                         companies: list[dict] | None = None,
                         contact_company: list[dict] | None = None,
                         deal_contacts: list[dict] | None = None) -> list[FakeResponse]:
    return [
        FakeResponse({"results": contacts}),
        FakeResponse({"results": deals or []}),
        FakeResponse({"results": companies or []}),
        FakeResponse({"results": contact_company or []}),
        FakeResponse({"results": deal_contacts or []}),
    ]


def live_adapter(_responses: list[FakeResponse], **kwargs: Any) -> HubSpotMockAdapter:
    return HubSpotMockAdapter(mode="live", api_key="test-token", sleep=lambda _delay: None, **kwargs)


def test_live_contacts_fetch_and_worker_create_two_entities() -> None:
    responses = live_event_responses(contacts=[
        {"id": "c1", "properties": {"email": "one@example.com", "firstname": "One", "lastname": "A"}},
        {"id": "c2", "properties": {"email": "two@example.com", "firstname": "Two", "lastname": "B"}},
    ])
    with patch("jm_hosted.connectors.hubspot.requests.request", side_effect=responses):
        worker = ConnectorWorker(live_adapter(responses))
        worker.run_once()
    assert len(worker.store.entities) == 2
    assert worker.health()["mode"] == "live"


def test_deal_stage_change_normalizes_timeline_fields() -> None:
    adapter = HubSpotMockAdapter()
    normalized = adapter.normalize({"event_id": "s1", "object_type": "deal", "object_id": "d1",
                                    "event_type": "deal.stage_changed", "properties": {"dealstage": "closedwon"},
                                    "change": {"field": "dealstage", "old_value": "open", "new_value": "closedwon"}})
    assert normalized["timeline"]["event_type"] == "stage_changed"
    assert normalized["timeline"]["event_data"]["stage"] == "closedwon"


def test_company_association_creates_works_at_link() -> None:
    responses = live_event_responses(
        contacts=[{"id": "c1", "properties": {"email": "one@example.com", "firstname": "One"}}],
        companies=[{"id": "co1", "properties": {"name": "Acme"}}],
        contact_company=[{"from": {"id": "c1"}, "to": [{"id": "co1"}]}],
    )
    with patch("jm_hosted.connectors.hubspot.requests.request", side_effect=responses):
        worker = ConnectorWorker(live_adapter(responses))
        worker.run_once()
    assert any(link["link_type"] == "works_at" for link in worker.store.links)


def test_deal_association_creates_owned_by_link() -> None:
    responses = live_event_responses(
        contacts=[{"id": "c1", "properties": {"email": "one@example.com", "firstname": "One"}}],
        deals=[{"id": "d1", "properties": {"dealname": "Renewal", "dealstage": "open"}}],
        deal_contacts=[{"from": {"id": "d1"}, "to": [{"id": "c1"}]}],
    )
    with patch("jm_hosted.connectors.hubspot.requests.request", side_effect=responses):
        worker = ConnectorWorker(live_adapter(responses))
        worker.run_once()
    assert any(link["link_type"] == "owned_by" for link in worker.store.links)


def test_email_dedup_is_case_insensitive() -> None:
    resolver = ResolutionPipeline()
    adapter = HubSpotMockAdapter()
    first = adapter.normalize({"object_type": "contact", "object_id": "c1", "properties": {"email": "A@EXAMPLE.COM"}})
    second = adapter.normalize({"object_type": "contact", "object_id": "c2", "properties": {"email": " a@example.com "}})
    assert resolver.resolve(first).entity_id == resolver.resolve(second).entity_id


def test_name_similarity_091_auto_merges() -> None:
    assert normalized_levenshtein("Alice Smith", "Alice Smyth") >= 0.90
    resolver = ResolutionPipeline()
    resolver.resolve({"source_id": "1", "entity_type": "contact", "display_name": "Alice Smith"})
    result = resolver.resolve({"source_id": "2", "entity_type": "contact", "display_name": "Alice Smyth"})
    assert result.action == "merged"


def test_name_similarity_084_surfaces_candidate() -> None:
    resolver = ResolutionPipeline()
    resolver.resolve({"source_id": "1", "entity_type": "contact", "display_name": "Alice Smith"})
    name = "Alicia Smith"
    assert 0.80 <= normalized_levenshtein("Alice Smith", name) < 0.90
    result = resolver.resolve({"source_id": "2", "entity_type": "contact", "display_name": name})
    assert result.action == "created_with_candidate" and result.candidate is not None


def test_name_similarity_079_creates_without_candidate() -> None:
    resolver = ResolutionPipeline()
    resolver.resolve({"source_id": "1", "entity_type": "contact", "display_name": "Alice Smith"})
    name = "Bob Jones"
    assert normalized_levenshtein("Alice Smith", name) < 0.80
    result = resolver.resolve({"source_id": "2", "entity_type": "contact", "display_name": name})
    assert result.action == "created" and result.candidate is None


def test_429_retries_with_backoff() -> None:
    responses = live_event_responses(contacts=[{"id": "c1", "properties": {"email": "a@example.com"}}])
    responses.insert(0, FakeResponse({}, 429, {"Retry-After": "0"}))
    delays: list[float] = []
    adapter = HubSpotMockAdapter(mode="live", api_key="token", sleep=delays.append)
    with patch("jm_hosted.connectors.hubspot.requests.request", side_effect=responses):
        adapter.poll()
    assert delays and adapter.health()["rate_limit_hits"] >= 1


def test_pagination_cursor_fetches_all_pages() -> None:
    responses = [
        FakeResponse({"results": [{"id": "c1", "properties": {"email": "a@example.com"}}],
                      "paging": {"next": {"after": "next-page"}}}),
        FakeResponse({"results": [{"id": "c2", "properties": {"email": "b@example.com"}}]}),
        FakeResponse({"results": []}), FakeResponse({"results": []}), FakeResponse({"results": []}),
        FakeResponse({"results": []}),
    ]
    with patch("jm_hosted.connectors.hubspot.requests.request", side_effect=responses) as request:
        events = live_adapter(responses).poll()
    assert {item["object_id"] for item in events} == {"c1", "c2"}
    assert request.call_count == 5
    assert [call.args[0] for call in request.call_args_list] == ["GET", "GET", "GET", "GET", "POST"]
    assert request.call_args.kwargs["json"] == {"inputs": [{"id": "c1"}, {"id": "c2"}]}


def test_idempotent_resync_does_not_duplicate_entities() -> None:
    raw = {"event_id": "same", "object_type": "contact", "object_id": "c1",
           "properties": {"email": "same@example.com", "firstname": "Same"}}
    worker = ConnectorWorker(HubSpotMockAdapter([raw]))
    worker.process_batch([raw])
    worker.process_batch([raw])
    assert len(worker.store.entities) == 1 and worker.stats.skipped_duplicates == 1


def test_resolution_stats_endpoint_returns_counts() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        response = client.get("/v1/connectors/resolution/stats", headers={"X-API-Key": "demo-owner-a"})
    assert response.status_code == 200 and response.json()["candidate_count"] == 0


def test_candidate_resolve_accept_merges_entities() -> None:
    app: Any = create_app(in_memory=True)
    with TestClient(app) as client:
        worker = app.state.connector_workers.setdefault("tenant-a", ConnectorWorker(HubSpotMockAdapter()))
        worker.resolver.resolve({"source_id": "1", "entity_type": "contact", "display_name": "Alice Smith"})
        result = worker.resolver.resolve({"source_id": "2", "entity_type": "contact", "display_name": "Alicia Smith"})
        candidate_id = result.candidate.candidate_id
        response = client.post(f"/v1/connectors/resolution/candidates/{candidate_id}/resolve",
                               headers={"X-API-Key": "demo-owner-a"}, json={"decision": "accept"})
    assert response.status_code == 200 and response.json()["status"] == "accepted"


def test_candidate_resolve_reject_keeps_entities() -> None:
    app: Any = create_app(in_memory=True)
    with TestClient(app) as client:
        worker = app.state.connector_workers.setdefault("tenant-a", ConnectorWorker(HubSpotMockAdapter()))
        worker.resolver.resolve({"source_id": "1", "entity_type": "contact", "display_name": "Alice Smith"})
        result = worker.resolver.resolve({"source_id": "2", "entity_type": "contact", "display_name": "Alicia Smith"})
        candidate_id = result.candidate.candidate_id
        response = client.post(f"/v1/connectors/resolution/candidates/{candidate_id}/resolve",
                               headers={"X-API-Key": "demo-owner-a"}, json={"decision": "reject"})
        assert response.status_code == 200
        assert len(worker.resolver.entities) == 2


def test_connector_routes_require_tenant_auth() -> None:
    with TestClient(create_app(in_memory=True)) as client:
        assert client.get("/v1/connectors/hubspot/status").status_code == 401
