"""Adapter admission through the HTTP scan boundary."""

from typing import Any
from uuid import uuid4

from jm_hosted.scoring.extractor_adapters import Rows
from jm_hosted.scoring.expertise_extraction import FieldValue
from tests.test_expertise_policy import expertise_desk as expertise_desk
from tests.test_expertise_scan import Pilot, expertise_pilot as expertise_pilot


def candidate(pilot: Pilot, row: dict[str, Any]) -> dict[str, Any]:
    return dict(pilot.scan(pilot.body(row))["items"][0])


def test_deterministic_adapter_passes_all_9_checks(pilot: Pilot) -> None:
    item = candidate(pilot, pilot.row())
    assert item["reason"] == "eligible" and item["actionable"]
    assert item["eligibility"] == "cold" and item["distance"] <= item["radius"]


def test_reject_on_failed_geometry_check(pilot: Pilot) -> None:
    pilot.bundle["radius"]["claims"] = 0
    item = candidate(pilot, pilot.row())
    assert item["distance"] > item["radius"] and item["reason"] == "outside_radius"

    class Echo:
        region = "fixture"
        retention_days = 0

        async def extract(self, rows: Rows) -> list[tuple[FieldValue, ...]]:
            return list(rows)

    d = pilot.d
    policy_url = d.base + "/expertise/policy"
    policy = d.client.get(policy_url, headers=d.headers).json()
    assert d.client.put(
        policy_url, headers=d.headers, json={**policy, "external_extraction": True}
    ).is_success
    pilot.bundle.update(
        extractor="provider-v1", provider_region="fixture", provider_retention_days=0
    )
    d.state.expertise_provider = Echo()
    provider = pilot.scan({**pilot.body(), "extractor": "provider-v1"})["items"][0]
    assert (
        provider["reason"] == "outside_radius"
        and provider["distance"] == item["distance"]
    )


def test_reject_on_incomplete_coverage(pilot: Pilot) -> None:
    item = candidate(pilot, {**pilot.row(), "values": {}})
    assert item["field_reason"] == "invalid_factors" and not item["actionable"]


def test_reject_on_non_finite_values(pilot: Pilot) -> None:
    for value in (float("nan"), float("inf")):
        item = candidate(pilot, pilot.row(value))
        assert item["field_reason"] == "invalid_factors" and not item["actionable"]


def test_reject_on_low_confidence(pilot: Pilot) -> None:
    pilot.bundle["confidence"]["percent"] = 0.7
    report = pilot.scan(pilot.body(pilot.row(), pilot.row(30, "percent")))
    assert report["reason_counts"] == {"eligible": 1, "low_confidence": 1}


def test_reject_on_graduated_entity(pilot: Pilot) -> None:
    for _ in range(5):
        pilot.d.final(pilot.d.score())
    assert candidate(pilot, pilot.row())["reason"] == "established_entity"


def test_reject_on_clipping_attempt(pilot: Pilot) -> None:
    item = candidate(pilot, pilot.row(101, "percent"))
    assert not item["actionable"] and not item["factors"]


def test_stale_calibration_rejected(pilot: Pilot) -> None:
    pilot.bundle["scorer_revision"] += 1
    assert candidate(pilot, pilot.row())["reason"] == "uncalibrated"


def test_unknown_entity_creatable(pilot: Pilot) -> None:
    row = {**pilot.row(), "entity_id": str(uuid4())}
    assert candidate(pilot, row)["reason"] == "ambiguous_entity"
    d = pilot.d
    registered = d.client.post(
        "/v1/entities",
        headers=d.headers,
        json={
            "entity_type": "person",
            "display_name": "New subject",
            "space_id": d.sid,
        },
    )
    assert registered.status_code == 201
    assert candidate(pilot, {**row, "entity_id": registered.json()["id"]})["actionable"]


def test_parity_with_s1s4_fixtures(pilot: Pilot) -> None:
    source = pilot.body(pilot.row(30, "percent"), pilot.row(-1))
    baseline = pilot.scan(source)
    pilot.bundle["extractor"] = "structured_row"
    compared = pilot.scan({**source, "extractor": "structured_row"})
    for result in (baseline, compared):
        for item in result["items"]:
            item.pop("candidate_id")
        for field in ("scan_id", "expires_at", "extractor_version"):
            result.pop(field)
    assert compared == baseline
