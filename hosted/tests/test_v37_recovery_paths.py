"""Verify rejection and recovery at the expertise boundary with local provider transports."""
import asyncio
import json
from typing import Any
from uuid import uuid4

import pytest

from jm_hosted.db.models import expertise_capacity, expertise_reviews, extractor_credentials
from jm_hosted.safety import extractor_destination
from tests.test_expertise_policy import expertise_desk as expertise_desk
from tests.test_expertise_review import body, issue, verify
from tests.test_expertise_scan import Pilot, expertise_pilot as expertise_pilot
from tests.test_extractor_registry import Registry, registry as registry
from tests.test_replay_fix import rows
from tests.test_webhook_adapter import transport


@pytest.mark.parametrize(("change", "expected"), [
    ("unenrolled", 403), ("empty-text", 422), ("text-limit", 413), ("duplicate-field", 422),
])
def test_rejected_sources_never_reserve_or_dispatch(pilot: Pilot, change: str, expected: int) -> None:
    source = pilot.body()
    if change == "unenrolled":
        source["source_ref"] = str(uuid4())
    if change in {"empty-text", "text-limit"}:
        source["input"] = dict(kind="text", category="claims", entity_id=pilot.d.eid,
                               text=" " if change == "empty-text" else "risk=30%\n" * 101)
    raw = json.dumps(source)
    if change == "duplicate-field":
        raw = '{"source_version":1,' + raw[1:]
    result = pilot.d.client.post(pilot.d.base + "/expertise/scan", content=raw,
                                 headers={**pilot.d.headers, "Content-Type": "application/json",
                                          "Idempotency-Key": str(uuid4())})
    assert result.status_code == expected, result.text
    assert not pilot.stored()


@pytest.mark.parametrize(("changes", "status", "detail"), [
    ({"executed_action": "different-action"}, 422, "Unknown action"),
    ({"factors": {"risk": 0.95}}, 409, "Factors differ from issued hint"),
])
def test_invalid_hint_review_can_recover(
    pilot: Pilot, changes: dict[str, Any], status: int, detail: str,
) -> None:
    correct = body(issue(pilot))
    refused = verify(pilot.d, {**correct, **changes})
    assert refused.status_code == status and refused.json()["detail"] == detail
    assert not rows(pilot.d, expertise_reviews)
    accepted = verify(pilot.d, correct)
    assert accepted.status_code == 200 and accepted.json()["learned"] is False
    assert len(rows(pilot.d, expertise_reviews)) == 1


def test_readiness_rechecks_rotated_registration_before_sending(
    registry: Registry, monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry.register()
    registry.provision()
    original = extractor_destination.resolve

    async def rotate(url: str) -> Any:
        destination = await original(url)
        await asyncio.to_thread(registry.provision, 2, "new-fixture-value")
        return destination

    monkeypatch.setattr(extractor_destination, "resolve", rotate)
    transport(monkeypatch, lambda request: pytest.fail("Stale readiness credential reached transport"))
    reply = registry.d.client.get(registry.url + "/remote/health", headers=registry.d.headers)
    assert reply.status_code == 409 and reply.json()["detail"] == "Extractor binding changed"
    assert not rows(registry.d, expertise_capacity)


def test_known_daily_exhaustion_rejects_before_scan_reservation(
    pilot: Pilot, registry: Registry, monkeypatch: pytest.MonkeyPatch,
) -> None:
    reg = registry.register()
    registry.provision()
    pilot.bundle.update(extractor="remote", registration_id=reg["registration_id"],
                        registration_revision=2, provider_region="us", provider_retention_days=0)
    settings = pilot.d.state.settings.model_copy(update={"jm_extractor_registration_daily_calls": 0})
    monkeypatch.setattr(pilot.d.state, "settings", settings)
    transport(monkeypatch, lambda request: pytest.fail("Exhausted provider reached transport"))
    result = pilot.send({**pilot.body(), "extractor": "remote"})
    assert result.status_code == 429 and int(result.headers["Retry-After"]) > 0
    assert not pilot.stored() and not rows(pilot.d, expertise_capacity)


def test_queue_child_foreign_keys_bind_scope_and_job_identity(migrated_url: str) -> None:
    from sqlalchemy import create_engine, inspect
    engine = create_engine(migrated_url)
    try:
        schema = inspect(engine)
        for table, local_id in (("brain_sources", "id"), ("brain_scan_keys", "scan_id")):
            fks = schema.get_foreign_keys(table)
            scoped = [fk for fk in fks if fk["constrained_columns"] == ["tenant_id", "space_id", local_id]]
            assert len(scoped) == 1
            assert scoped[0]["referred_table"] == "brain_jobs"
            assert scoped[0]["referred_columns"] == ["tenant_id", "space_id", "id"]
            assert scoped[0]["options"]["ondelete"] == "CASCADE"
    finally:
        engine.dispose()


def test_rejected_rotations_preserve_bound_credential(registry: Registry) -> None:
    registry.register()
    registry.provision()
    path = registry.url + "/remote/credential"
    original = rows(registry.d, extractor_credentials)[0]
    payload = {"credential_ref": registry.cfg["credential_ref"], "expected_revision": 2, "value": "next-fixture"}
    refusals: list[tuple[dict[str, Any], int]] = [
        ({"credential_ref": str(uuid4())}, 409), ({"expected_revision": 1}, 409), ({"value": "two words"}, 422),
    ]
    for change, status in refusals:
        reply = registry.d.client.put(path, headers=registry.d.headers, json={**payload, **change})
        assert reply.status_code == status
        assert original == rows(registry.d, extractor_credentials)[0]
    accepted = registry.d.client.put(path, headers=registry.d.headers, json=payload)
    assert accepted.status_code == 200 and accepted.json()["revision"] == 3
    assert rows(registry.d, extractor_credentials)[0]["encrypted_value"] != original["encrypted_value"]


def test_registration_admission_precedes_credential_custody(registry: Registry) -> None:
    refusals: list[tuple[dict[str, Any], int]] = [
        ({"source_refs": [str(uuid4())]}, 403), ({"kind": "llm", "formats": ["text"]}, 422),
    ]
    for change, status in refusals:
        reply = registry.d.client.post(registry.url, headers=registry.d.headers, json={**registry.cfg, **change})
        assert reply.status_code == status
        assert "remote" not in {item["name"] for item in registry.d.client.get(
            registry.url, headers=registry.d.headers).json()}
    missing = registry.d.client.put(registry.url + "/remote/credential", headers=registry.d.headers, json={
        "credential_ref": registry.cfg["credential_ref"], "expected_revision": 1, "value": "test-only"})
    assert missing.status_code == 404
    assert not rows(registry.d, extractor_credentials)
    assert registry.register()["revision"] == 1


@pytest.mark.parametrize("pool", ["api", "journal"])
def test_disconnected_idle_session_is_replaced(recovery_postgres_url: str, pool: str) -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from jm_hosted.storage.erasure import ErasureJournal
    from jm_hosted.storage.postgres import PostgresStore

    url = make_url(recovery_postgres_url)
    if pool == "api":
        engine = PostgresStore(recovery_postgres_url).engine
    else:
        engine = ErasureJournal(recovery_postgres_url, url.set(database="unused_product")).engine

    async def exercise() -> None:
        try:
            async with engine.connect() as session:
                pid = await session.scalar(text("SELECT pg_backend_pid()"))
            # Close only the idle session just opened by this test-owned pool.
            admin = create_engine(url.set(drivername="postgresql+psycopg2"))
            try:
                with admin.connect() as connection:
                    assert connection.scalar(text("SELECT pg_terminate_backend(:pid, 3000)"), {"pid": pid})
            finally:
                admin.dispose()
            async with engine.connect() as session:
                replacement = await session.scalar(text("SELECT pg_backend_pid()"))
                assert replacement and replacement != pid
        finally:
            await engine.dispose()

    asyncio.run(exercise())
