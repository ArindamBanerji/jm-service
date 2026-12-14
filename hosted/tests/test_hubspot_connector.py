from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from jm_hosted.connectors.hubspot import HubSpotMockAdapter
from jm_hosted.connectors.resolution import ResolutionPipeline, normalized_levenshtein
from jm_hosted.connectors.worker import ConnectorWorker


def event(event_id: str, object_type: str, object_id: str, *, name: str = "Ada Lovelace", email: str | None = None,
          associations: dict | None = None, event_type: str | None = None, change: dict | None = None) -> dict:
    properties = {"name": name, "firstname": name.split()[0], "lastname": name.split()[-1]}
    if email:
        properties["email"] = email
    return {"event_id": event_id, "event_type": event_type or f"{object_type}.created",
            "object_type": object_type, "object_id": object_id, "properties": properties,
            "associations": associations or {}, "change": change or {}}


def test_mock_adapter_returns_valid_fixture_events() -> None:
    adapter = HubSpotMockAdapter()
    batch = adapter.poll()
    assert batch and {row["object_type"] for row in batch} == {"contact", "deal", "company"}
    assert adapter.health()["last_poll_at"] is not None


def test_normalization_maps_contact_to_entity_contract() -> None:
    normalized = HubSpotMockAdapter().normalize(event("1", "contact", "c1", email="ADA@EXAMPLE.COM"))
    assert normalized["kind"] == "entity"
    assert normalized["entity_type"] == "contact"
    assert normalized["display_name"] == "Ada Lovelace"
    assert normalized["email"] == "ADA@EXAMPLE.COM"


def test_normalization_maps_deal_and_company() -> None:
    adapter = HubSpotMockAdapter()
    deal = adapter.normalize(event("1", "deal", "d1", name="Renewal"))
    company = adapter.normalize(event("2", "company", "co1", name="Acme"))
    assert deal["entity_type"] == "deal" and deal["display_name"] == "Renewal"
    assert company["entity_type"] == "company" and company["display_name"] == "Acme"


def test_stage_and_property_changes_become_timeline_events() -> None:
    adapter = HubSpotMockAdapter()
    stage = adapter.normalize(event("1", "deal", "d1", event_type="deal.stage_changed",
                                    change={"field": "dealstage", "old_value": "a", "new_value": "b"}))
    prop = adapter.normalize(event("2", "contact", "c1", event_type="contact.property_changed",
                                   change={"field": "lifecyclestage", "old_value": "lead", "new_value": "customer"}))
    assert stage["kind"] == prop["kind"] == "timeline"
    assert stage["timeline"]["event_data"]["field"] == "dealstage"
    assert prop["timeline"]["event_data"]["new_value"] == "customer"


def test_email_dedup_is_case_insensitive_and_merges() -> None:
    resolver = ResolutionPipeline()
    adapter = HubSpotMockAdapter()
    first = resolver.resolve(adapter.normalize(event("1", "contact", "c1", email="Ada@Example.com")))
    second = resolver.resolve(adapter.normalize(event("2", "contact", "c2", name="Different Name", email=" ada@example.COM ")))
    assert first.entity_id == second.entity_id
    assert second.action == "merged" and second.match_method == "email"


def test_name_dedup_respects_configured_threshold() -> None:
    resolver = ResolutionPipeline(threshold=0.99)
    adapter = HubSpotMockAdapter()
    resolver.resolve(adapter.normalize(event("1", "contact", "c1", name="Alice Smith")))
    result = resolver.resolve(adapter.normalize(event("2", "contact", "c2", name="Alice Smyth")))
    assert normalized_levenshtein("Alice Smith", "Alice Smyth") < 0.99
    assert result.action == "created_with_candidate"
    assert len(resolver.pending_candidates()) == 1


def test_cross_entity_links_are_created_for_contact_company_and_deal() -> None:
    adapter = HubSpotMockAdapter([
        event("co", "company", "co1", name="Acme"),
        event("ct", "contact", "c1", associations={"associatedCompanyId": "co1"}),
        event("dl", "deal", "d1", name="Renewal", associations={"contactIds": ["c1"], "companyIds": ["co1"]}),
    ])
    worker = ConnectorWorker(adapter)
    worker.run_once()
    assert {row["link_type"] for row in worker.store.links} == {"company", "contact"}
    assert len(worker.store.links) == 3


def test_low_confidence_merge_candidate_is_surfaced_for_review() -> None:
    resolver = ResolutionPipeline(threshold=0.90)
    adapter = HubSpotMockAdapter()
    resolver.resolve(adapter.normalize(event("1", "contact", "c1", name="Jon Smith")))
    result = resolver.resolve(adapter.normalize(event("2", "contact", "c2", name="Jane Smith")))
    assert result.candidate is not None
    assert result.candidate.status == "pending"
    assert result.action == "created_with_candidate"


def test_worker_is_idempotent_for_duplicate_provider_events() -> None:
    raw = event("same", "contact", "c1", email="a@example.com")
    worker = ConnectorWorker(HubSpotMockAdapter([raw]))
    worker.run_once()
    worker.process_batch([raw])
    assert worker.stats.processed == 1
    assert worker.stats.skipped_duplicates == 1
    assert len(worker.store.entities) == 1


def test_worker_isolates_bad_event_and_processes_following_event() -> None:
    bad = event("bad", "widget", "w1")
    good = event("good", "contact", "c1", email="good@example.com")
    worker = ConnectorWorker(HubSpotMockAdapter([bad, good]))
    worker.run_once()
    assert worker.stats.errors == 1
    assert worker.stats.processed == 1
    assert len(worker.store.entities) == 1


def test_rate_limit_counter_tracks_requests_in_ten_second_window() -> None:
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    adapter = HubSpotMockAdapter([event("1", "contact", "c1")], clock=lambda: now[0], rate_limit=2)
    adapter.poll(limit=1)
    adapter.poll(limit=1)
    assert adapter.poll(limit=1) == []
    assert adapter.health()["requests_in_window"] == 2
    now[0] += timedelta(seconds=11)
    assert adapter.health()["requests_in_window"] == 0


def test_health_reports_error_count_and_worker_interval() -> None:
    adapter = HubSpotMockAdapter([event("bad", "widget", "w1")])
    worker = ConnectorWorker(adapter, poll_interval_seconds=15)
    worker.run_once()
    health = worker.health()
    assert health["worker_errors"] == 1
    assert health["poll_interval_seconds"] == 15
    assert health["error_count"] == 1


def test_false_merge_and_link_rates_are_exposed() -> None:
    resolver = ResolutionPipeline()
    resolver.record_false_merge()
    resolver.record_false_link()
    assert resolver.metrics()["false_merge_rate"] == 0.0
    assert resolver.metrics()["false_link_rate"] == 0.0
    resolver.metrics_state.merges = 2
    resolver.metrics_state.links = 4
    assert resolver.metrics()["false_merge_rate"] == 0.5
    assert resolver.metrics()["false_link_rate"] == 0.25


def test_connector_migration_has_expected_revision_and_tables() -> None:
    path = Path(__file__).parents[1] / "migrations" / "versions" / "030_connectors.py"
    text = path.read_text(encoding="utf-8")
    assert 'revision = "030_connectors"' in text
    for table in ("connector_config", "connector_events", "resolution_candidates"):
        assert f'"{table}"' in text

