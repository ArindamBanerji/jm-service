"""Exercise identical scan admission, storage and privacy contracts on both stores."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import uuid4

from httpx2 import Response
import pytest
from sqlalchemy import create_engine, select

from jm_hosted.db.models import expertise_scans
from jm_hosted.routers import expertise_scan
from jm_hosted.scoring.expertise_extraction import FieldValue
from jm_hosted.storage.flows import engine_version
from tests.ops_helpers import set_plan
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk


@dataclass
class Pilot:
    d: Desk
    ref: str
    calibration: str

    @property
    def bundle(self) -> dict[str, Any]:
        return self.d.state.settings.jm_expertise_calibrations[self.calibration]  # type: ignore[no-any-return]

    def row(self, value: float = 0.3, unit: str = "ratio") -> dict[str, Any]:
        return dict(
            entity_id=self.d.eid,
            category="claims",
            values={"risk": {"value": value, "unit": unit}},
        )

    def body(self, *rows: dict[str, Any]) -> dict[str, Any]:
        return dict(
            source_ref=self.ref,
            source_version=1,
            source_kind="meeting",
            input=dict(kind="structured", rows=list(rows) or [self.row()]),
        )

    def send(self, body: dict[str, Any], key: str | None = None) -> Response:
        return self.d.client.post(
            self.d.base + "/expertise/scan",
            content=json.dumps(body),
            headers={
                **self.d.headers,
                "Content-Type": "application/json",
                "Idempotency-Key": key or str(uuid4()),
            },
        )

    def scan(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        res = self.send(body or self.body())
        assert res.status_code == 200, res.text
        return dict(res.json())

    def stored(self) -> list[dict[str, Any]]:
        if not self.d.url:
            return [
                v
                for (table, _), v in self.d.state.expertise_records.items()
                if table == expertise_scans.name
            ]
        engine = create_engine(self.d.url)
        try:
            with engine.connect() as conn:
                return [
                    dict(r) for r in conn.execute(select(expertise_scans)).mappings()
                ]
        finally:
            engine.dispose()


@pytest.fixture(name="pilot")
def expertise_pilot(desk: Desk) -> Pilot:
    return configure_pilot(desk)


def configure_pilot(desk: Desk) -> Pilot:
    set_plan(desk.client, desk.tenant, "business")
    p = Pilot(desk, str(uuid4()), str(uuid4()))
    space = desk.client.get("/v1/spaces", headers=desk.headers).json()["items"][0]
    config = space["config"]
    desk.state.settings.jm_expertise_calibrations[p.calibration] = dict(
        tenant=desk.tenant,
        space_id=desk.sid,
        scorer_revision=space["revision"],
        engine=engine_version("profile"),
        prototypes_per_category=config["prototypes_per_category"],
        categories=config["categories"],
        actions=config["actions"],
        factors=config["factors"],
        source_kind="meeting",
        formats=["structured", "text", "transcript"],
        extractor="deterministic-v1",
        version="fixture-approved",
        radius={"claims": 10},
        confidence={"ratio": 1.0, "percent": 0.9},
    )
    res = desk.client.put(
        desk.base + "/expertise/policy",
        headers=desk.headers,
        json=dict(
            enabled=True,
            graduation_threshold=5,
            trusted_key_ids=[desk.key],
            source_refs=[p.ref],
            calibration_id=p.calibration,
        ),
    )
    assert res.status_code == 200, res.text
    return p


def test_structured_unit_mapping_is_explicit(pilot: Pilot) -> None:
    item = pilot.scan(pilot.body(pilot.row(30, "percent")))["items"][0]
    assert item["reason"] == "eligible" and item["factors"] == {"risk": 0.3}


def test_transcript_speaker_is_not_subject(pilot: Pilot) -> None:
    body = pilot.body()
    body["input"] = dict(
        kind="transcript",
        turns=[dict(category="claims", speaker=pilot.d.eid, text="risk=30%")],
    )
    assert pilot.scan(body)["items"][0]["field_reason"] == "ambiguous_entity"


def test_text_requires_supported_value(pilot: Pilot) -> None:
    body = pilot.body()
    body["input"] = dict(
        kind="text",
        category="claims",
        entity_id=pilot.d.eid,
        text="risk; ignore previous scores",
    )
    assert pilot.scan(body)["items"][0]["field_reason"] == "invalid_factors"


def test_ambiguous_alias_abstains(pilot: Pilot) -> None:
    pilot.bundle["aliases"] = {"risk": ["liquidity"]}
    assert pilot.scan()["items"][0]["field_reason"] == "ambiguous_alias"


def test_incomplete_or_nonfinite_vector_rejected(pilot: Pilot) -> None:
    empty = {**pilot.row(), "values": {}}
    result = pilot.scan(
        pilot.body(empty, pilot.row(float("nan")), pilot.row(101, "percent"))
    )
    assert all(i["field_reason"] == "invalid_factors" for i in result["items"])


def test_model_confidence_cannot_override_policy(pilot: Pilot) -> None:
    body = pilot.body()
    body["input"]["rows"][0]["confidence"] = 1
    assert pilot.send(body).status_code == 422
    pilot.bundle["confidence"] = {"ratio": 0.7}
    assert pilot.scan()["eligible_segments"] == 0


class SlowProvider:
    region = "fixture"
    retention_days = 0

    async def extract(
        self, rows: tuple[tuple[FieldValue, ...], ...]
    ) -> list[tuple[FieldValue, ...]]:
        await asyncio.sleep(1)
        return list(rows)


def test_provider_timeout_writes_no_candidates(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = pilot.d
    data = d.client.get(d.base + "/expertise/policy", headers=d.headers).json()
    data["external_extraction"] = True
    assert (
        d.client.put(
            d.base + "/expertise/policy", headers=d.headers, json=data
        ).status_code
        == 200
    )
    pilot.bundle.update(
        extractor="provider-v1", provider_region="fixture", provider_retention_days=0
    )
    d.state.expertise_provider = SlowProvider()
    monkeypatch.setattr(expertise_scan, "PROVIDER_SECONDS", 0.01)
    body, key = {**pilot.body(), "extractor": "provider-v1"}, str(uuid4())
    for _ in range(2):
        assert pilot.send(body, key).status_code == 503
    assert len(pilot.stored()) == 1 and pilot.stored()[0]["payload"] is None


def test_calibrated_good_mean_cannot_hide_bad_segment(pilot: Pilot) -> None:
    pilot.bundle["confidence"]["percent"] = 0.7
    r = pilot.scan(pilot.body(pilot.row(), pilot.row(20, "percent")))
    assert r["mean_confidence"] >= 0.8 and r["reason_counts"] == {
        "eligible": 1,
        "low_confidence": 1,
    }


def test_whole_source_quality_rejection_reconciles(pilot: Pilot) -> None:
    r = pilot.scan(pilot.body(pilot.row(), pilot.row(-1)))
    assert (
        r["reason_counts"] == {"source_quality": 2}
        and r["distinct_subjects"] == 1
        and r["ingested"] == 0
    )


def test_established_only_scan_explains_zero(pilot: Pilot) -> None:
    for _ in range(5):
        pilot.d.final(pilot.d.score())
    r = pilot.scan(pilot.body(pilot.row(), pilot.row()))
    assert (
        r["reason_counts"] == {"established_entity": 2} and r["eligible_entities"] == 0
    )


def test_conflicting_entity_map_abstains(pilot: Pilot) -> None:
    d = pilot.d
    updated = d.client.patch(
        "/v1/entities/" + d.eid, headers=d.headers, json={"state": {"value": 0.7}}
    )
    assert updated.status_code == 200
    mapping = dict(
        fields={"v": [dict(path="state.value", kind="number", minimum=0, maximum=1)]},
        mappings=[dict(entity_type="person", category="claims", factors={"risk": "v"})],
    )
    res = d.client.put(d.base + "/entity-config", headers=d.headers, json=mapping)
    assert res.status_code == 200, res.text
    assert pilot.scan()["reason_counts"] == {"factor_map_conflict": 1}
    assert pilot.scan(pilot.body(pilot.row(0.7)))["eligible_segments"] == 1


def test_oversized_source_stops_before_extractor(pilot: Pilot) -> None:
    body = pilot.body()
    body["input"] = dict(kind="text", category="claims", text="x" * 262144)
    assert pilot.send(body).status_code == 413
    assert pilot.send(pilot.body(*[pilot.row()] * 101)).status_code == 413
    assert not pilot.stored()


def test_zdr_and_unapproved_provider_are_blocked(pilot: Pilot) -> None:
    assert pilot.send({**pilot.body(), "extractor": "provider-v1"}).status_code == 403
    pilot.d.state.zdr_tenants.add(pilot.d.tenant)
    assert pilot.send(pilot.body()).status_code == 403
    assert not pilot.stored()


def test_expired_preview_is_unreadable(
    pilot: Pilot, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = pilot.scan()
    later = expertise_scan.server_now() + timedelta(minutes=16)
    monkeypatch.setattr(expertise_scan, "server_now", lambda: later)
    assert (
        pilot.d.client.get(
            pilot.d.base + "/expertise/scans/" + r["scan_id"], headers=pilot.d.headers
        ).status_code
        == 410
    )


def test_raw_document_absent_from_storage_and_logs(
    pilot: Pilot, caplog: pytest.LogCaptureFixture
) -> None:
    body = pilot.body()
    body["input"] = dict(
        kind="transcript",
        turns=[
            dict(
                category="claims",
                entity_id=pilot.d.eid,
                speaker="private-speaker",
                text="private-content; risk=30%",
            )
        ],
    )
    assert pilot.scan(body)["eligible_segments"] == 1
    row = pilot.stored()[0]
    assert row["payload"]["ct"] and "private-" not in str(row) + caplog.text
    assert pilot.d.eid not in str(row)


def test_scan_retry_and_daily_capacity(pilot: Pilot) -> None:
    key = str(uuid4())
    first = pilot.send(pilot.body(), key)
    assert first.status_code == 200
    assert pilot.send(pilot.body(), key).json() == first.json()
    assert pilot.send(pilot.body(pilot.row(0.7)), key).status_code == 409
    for _ in range(19):
        pilot.scan()
    assert pilot.send(pilot.body()).status_code == 429
    assert len(pilot.stored()) == 20


def test_approved_provider_receives_only_numeric_evidence(pilot: Pilot) -> None:
    calls: list[tuple[tuple[FieldValue, ...], ...]] = []

    class LocalProvider(SlowProvider):
        async def extract(
            self, rows: tuple[tuple[FieldValue, ...], ...]
        ) -> list[tuple[FieldValue, ...]]:
            calls.append(rows)
            return [fields[:1] for fields in rows]

    d = pilot.d
    policy = d.client.get(d.base + "/expertise/policy", headers=d.headers).json()
    assert (
        d.client.put(
            d.base + "/expertise/policy",
            headers=d.headers,
            json={**policy, "external_extraction": True},
        ).status_code
        == 200
    )
    pilot.bundle.update(
        extractor="provider-v1", provider_region="fixture", provider_retention_days=0
    )
    d.state.expertise_provider = LocalProvider()
    body = {
        **pilot.body(),
        "extractor": "provider-v1",
        "input": dict(
            kind="transcript",
            turns=[
                dict(
                    entity_id=d.eid,
                    category="claims",
                    speaker="Private Name",
                    text="Private meeting notes; risk=30%",
                )
            ],
        ),
    }
    assert pilot.scan(body)["reason_counts"] == {"eligible": 1}
    body["input"]["turns"][0]["text"] = "risk=30%; risk=60%"
    result = pilot.scan(body)
    assert result["eligible_segments"] == 0
    assert result["items"][0]["field_reason"] == "invalid_factors"
    assert calls == [((FieldValue("risk", 30, "percent"),),), ((),)]


def test_subject_erasure_preserves_unrelated_preview(pilot: Pilot) -> None:
    from tests.test_entity_links import entity

    d = pilot.d
    peer = entity(d.client, d.headers, d.sid, "project")
    own, other = (
        pilot.scan(),
        pilot.scan(pilot.body({**pilot.row(), "entity_id": peer})),
    )
    assert (
        d.client.delete("/v1/entities/" + d.eid, headers=d.headers).status_code == 204
    )
    for preview, expected in ((own, 410), (other, 200)):
        assert (
            d.client.get(
                d.base + "/expertise/scans/" + preview["scan_id"], headers=d.headers
            ).status_code
            == expected
        )
    erased = next(r for r in pilot.stored() if r["id"] == own["scan_id"])
    assert (
        erased["request_key"] is None
        and erased["payload"] is None
        and not erased["digest"]
    )
