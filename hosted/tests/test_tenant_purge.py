from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from dakshineshwari_common import tenant
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted import purge
from jm_hosted.db.models import (billing_accounts, billing_batches, billing_events,
    checkout_intents, deliveries, entities, entity_config, entity_links, entity_timeline,
    entity_maps, entity_write_windows, entity_epochs, entity_checkpoints, entity_hooks, entity_memory,
    entity_dream_rules, entity_dream_schedules, entity_dream_runs, entity_dream_items, entity_dream_tenant_slots,
    event_binding_index, gold_decisions, metadata, meter_outbox,
    retired_subscriptions, tenants, webhook_configs)
from jm_hosted.db.models import (chain_propagation_log, decision_chains, graduation_ledger,
                                  judgment_capital_configs, spaces)
from jm_hosted.db.models import (
    expertise_capacity, expertise_dependencies, expertise_hints, expertise_replays, expertise_scans, expertise_reviews,
)
from jm_hosted.db.models import eval_agents, extractor_credentials, extractor_registrations, tasks
from jm_hosted.db.models import brain_jobs, brain_jobs_archive, brain_sources, brain_scan_budget, brain_scan_keys
from jm_hosted.storage.postgres import PostgresStore
from jm_hosted.storage.erasure import async_url
from jm_hosted.scoring.transfer import transfer_history, transfer_log


async def populate(store: PostgresStore, *, linked_dependency: bool = True) -> str:
    tenant_id = await store.provision_tenant(f"{uuid4()}@example.test", False, str(uuid4()))
    key_id = await store.create_key(tenant_id, tenant_id, "scorer")
    sid, receipt, obs, hook, entity, target_entity = (str(uuid4()) for _ in range(6))
    now = datetime.now(timezone.utc)
    month = now.date().replace(day=1)
    batch_id = str(uuid4())
    await store.rate_limit(key_id, 5, now)
    await store.create_space(tenant_id, dict(id=sid, name="s", config={}, shape=[1, 1, 1],
        tensor_cold=[0], tensor=[1], engine_version="test"))
    async with store.sessions.begin() as session:
        await session.execute(insert(entity_memory).values(space_id=sid, entity_id="shared-label",
                                                           count=1, sum_quality=1, sum_quality_sq=1))
        await session.execute(insert(entities).values(
            id=entity, tenant_id=tenant_id, entity_type="customer", display_name="fixture",
            metadata={}, created_at=now, updated_at=now))
        await session.execute(insert(entities).values(
            id=target_entity, tenant_id=tenant_id, entity_type="project", display_name="target",
            metadata={}, created_at=now, updated_at=now))
        scope = {"tenant_id": tenant_id, "space_id": sid}
        await session.execute(insert(tasks).values(**scope, id=str(uuid4()), name="run", status="open",
            metadata={}, created_at=now, decision_count=0, verified_count=0, verified_correct=0))
        await session.execute(insert(eval_agents).values(
            **scope, agent_id=str(uuid4()), name="claims", version="1", owner="risk",
            deployment_env="staging", is_active=True, created_at=now, updated_at=now))
        await session.execute(insert(gold_decisions).values(
            **scope, receipt_id=str(uuid4()), reference_id="shared-gold", category="routine",
            label="do", factors=[1], embedding=bytes(768 * 4), scored_at=now))
        registration = str(uuid4())
        await session.execute(insert(extractor_registrations).values(
            **scope, id=registration, name="fixture", config_json={}, approved_spaces=[sid],
            revision=1, enabled=True, created_at=now, updated_at=now))
        await session.execute(insert(extractor_credentials).values(
            **scope, id=str(uuid4()), registration_id=registration, credential_ref=str(uuid4()),
            destination_bound="https://fixture.example", encrypted_value=b"sealed fixture", rotation_at=now))
        job_id = str(uuid4())
        await session.execute(insert(brain_jobs).values(**scope, id=job_id, job_type="scan", priority=3,
            payload={"scan_id": job_id, "source_hash": "a" * 64}, status="pending", attempts=0,
            max_attempts=3, created_at=now, run_at=now))
        await session.execute(insert(brain_sources).values(**scope, id=job_id, envelope={}, expires_at=now))
        await session.execute(insert(brain_scan_keys).values(**scope, request_key=str(uuid4()), scan_id=job_id))
        await session.execute(insert(brain_scan_budget).values(tenant_id=tenant_id, period=now.date().replace(day=1), used=1))
        await session.execute(insert(brain_jobs_archive).values(**scope, id=str(uuid4()), job_type="scan",
            status="done", attempts=1, completed_at=now))
        hint_id = str(uuid4())
        await session.execute(insert(expertise_scans).values(
            **scope, id=str(uuid4()), request_key=str(uuid4()), digest="a" * 64,
            day=now.date(), expires_at=now, status="ready", payload={"fixture": "sealed"}))
        await session.execute(insert(expertise_hints).values(
            **scope, id=hint_id, entity_id=entity, source_identity="b" * 64,
            content_digest="c" * 64, day=now.date(), expires_at=now, payload={"fixture": "sealed"}))
        await session.execute(insert(expertise_replays).values(
            **scope, id=str(uuid4()), request_key=str(uuid4()), digest="d" * 64, receipt_id=hint_id))
        await session.execute(insert(expertise_reviews).values(
            **scope, id=str(uuid4()), receipt_id=hint_id, evidence_key="e" * 64,
            request_digest="f" * 64, final_slot="final", payload={"fixture": "sealed"}))
        await session.execute(insert(expertise_dependencies).values(
            **scope, id=str(uuid4()), receipt_id=hint_id, entity_id=target_entity))
        await session.execute(insert(expertise_capacity).values(
            **scope, id=str(uuid4()), bucket="space", day=now.date(), used=1))
        await session.execute(insert(entity_timeline).values(
            id=str(uuid4()), entity_id=entity, event_type="created", event_data={}, source="api", created_at=now))
        await session.execute(insert(entity_links).values(
            id=str(uuid4()), tenant_id=tenant_id, source_entity_id=entity,
            target_entity_id=target_entity, link_type="related_to", confidence=1.0,
            metadata={}, created_at=now))
        await session.execute(insert(entity_config).values(
            id=str(uuid4()), entity_id=entity, space_id=sid, factor_map={},
            extractor_version=1, created_at=now, updated_at=now))
        await session.execute(insert(entity_maps).values(
            space_id=sid, revision=1, definition={}, created_at=now))
        await session.execute(insert(entity_write_windows).values(
            tenant_id=tenant_id, minute=now.replace(second=0, microsecond=0), used=1))
        await session.execute(insert(entity_epochs).values(
            id=str(uuid4()), tenant_id=tenant_id, space_id=sid, epoch=0, state="draft",
            geometry_hash="e" * 64, categories=[], actions=[], factors=[], expressions={}, prior={}))
        await session.execute(insert(entity_checkpoints).values(
            id=str(uuid4()), tenant_id=tenant_id, space_id=sid, epoch=0,
            geometry_hash="e" * 64, state={}, mac="m" * 64))
        await session.execute(insert(judgment_capital_configs).values(
            space_id=sid, tenant_id=tenant_id, cost_per_error={"routine": 100.0},
            replacement_cost_per_decision=50.0, accuracy_without_learning=0.55,
            decisions_per_year=2000, updated_at=now))
        recipient, chain = str(uuid4()), str(uuid4())
        await session.execute(insert(spaces).values(tenant_id=tenant_id, id=recipient, name="recipient",
            config={}, shape=[1, 1, 1], tensor_cold=[0], tensor=[0], engine_version="test"))
        await session.execute(insert(decision_chains).values(id=chain, tenant_id=tenant_id, source_space_id=sid,
            target_space_id=recipient, factor_mapping={"risk":"risk"}))
        await session.execute(insert(chain_propagation_log).values(id=str(uuid4()), tenant_id=tenant_id,
            original_chain_id=chain, chain_id=chain, source_space_id=sid, target_space_id=recipient,
            source_receipt_id=receipt, factors_written={"risk":0.5}, status="success", propagated_at=now))
        await session.execute(insert(transfer_log).values(id=str(uuid4()), tenant_id=tenant_id,
            source_space_id=sid, target_space_id=recipient, transferred_at=now, centroid_count=1,
            category_count=1, factor_coverage={"risk":1}))
        await session.execute(insert(transfer_history).values(
            id=str(uuid4()), tenant_id=tenant_id, recipient_space_id=sid,
            donor_space_id=sid, created_at=now, decisions_at_transfer=0,
            donor_verified_count=0, donor_accuracy=1.0,
            donor_gate_status={"status": "OPEN"}, mapping={}, package={}, pre_state={}))
    await store.save_decision(tenant_id, dict(receipt_id=receipt, space_id=sid, request_key=str(uuid4()),
        request_hash="hash", mac_key_version=1, reference_id="ref", reference_tags=[], category="routine",
        factors=[1], tenant_zdr=False, action="do", cold_action="do", score_response={},
        revision=0, scored_at=now))
    async with store.sessions.begin() as session:
        await session.execute(insert(graduation_ledger).values(
            id=str(uuid4()), space_id=sid, tenant_id=tenant_id, category_id="routine",
            previous_level="SHADOW", new_level="PROPOSE", timestamp=now,
            evidence_json={"verified_count": 1, "correct_count": 1, "accuracy": 1.0,
                           "wilson_lower_bound": 0.2, "conservation_check": True, "theta_min": 0.8},
            trigger="threshold_met", receipt_id=receipt))
    await store.save_observation(tenant_id, receipt, dict(id=obs, evidence_id="example", evidence_hash="h",
        observed_at=now, verified_at=now, oracle_version="test", verdict="CONFIRM", executed_action="do",
        resolved_action="do", response={}))
    async with store.sessions.begin() as session:
        await session.execute(insert(entity_hooks).values(
            id=str(uuid4()), tenant_id=tenant_id, space_id=sid, entity_id=entity, epoch=0,
            hook_type="fixture", source_receipt_id=receipt, source_observation_id=obs,
            payload={}, applies_to_epoch=True))
        from jm_hosted.db.models import entity_dependencies
        if linked_dependency:
            await session.execute(insert(entity_dependencies).values(receipt_id=receipt, edge_id=str(uuid4()),
                tenant_id=tenant_id, source_id=target_entity, source_revision=1, edge_revision=1))
        dream_rule = str(uuid4()); dream_run = str(uuid4())
        await session.execute(insert(entity_dream_rules).values(
            id=dream_rule, tenant_id=tenant_id, space_id=sid, rule_version=1, name="fixture",
            rule_type="recompute", definition={"fields": ["state.x"]}, status="active", created_by="owner",
            created_at=now, updated_at=now))
        await session.execute(insert(entity_dream_schedules).values(
            id=str(uuid4()), tenant_id=tenant_id, space_id=sid, rule_id=dream_rule,
            interval_seconds=3600, enabled=False, revision=1, created_at=now, updated_at=now))
        await session.execute(insert(entity_dream_runs).values(
            id=dream_run, tenant_id=tenant_id, space_id=sid, rule_id=dream_rule, rule_version=1,
            epoch=0, trigger="manual", status="completed", next_due_at=now, created_at=now, updated_at=now))
        await session.execute(insert(entity_dream_items).values(
            id=str(uuid4()), tenant_id=tenant_id, space_id=sid, run_id=dream_run, entity_id=entity,
            rule_version=1, state="completed", attempts=1, result={"ok": True}, updated_at=now))
        await session.execute(insert(entity_dream_tenant_slots).values(
            tenant_id=tenant_id, last_served_at=now, updated_at=now))
    async with store.sessions.begin() as session:
        await session.execute(insert(retired_subscriptions).values(tenant_id=tenant_id, subscription_id="sub_old_" + tenant_id))
        await session.execute(insert(webhook_configs).values(id=hook, space_id=sid, url="https://example.test",
            secret_ciphertext=b"fixture", events=["CONFIRM"]))
        await session.execute(insert(deliveries).values(id=str(uuid4()), hook_id=hook, observation_id=obs,
            payload={}, due_at=now, state="pending"))
        await session.execute(update(tenants).where(tenants.c.id == tenant_id)
                              .values(paddle_customer_id="ctm_" + tenant_id))
        await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tenant_id)
                              .values(writable_space=sid, paddle_subscription_id="sub_" + tenant_id))
        await session.execute(insert(checkout_intents).values(transaction_id="txn_" + tenant_id,
            tenant_id=tenant_id, customer_id="ctm_" + tenant_id, price_id="base", created_at=now))
        await session.execute(insert(meter_outbox).values(receipt_id=receipt, tenant_id=tenant_id,
            month=month, quantity=1, plan="pro", unit_usd=0, state="pending", due_at=now))
        await session.execute(insert(billing_batches).values(id=batch_id, tenant_id=tenant_id,
            month=month, amount_cents=1, carry_out_usd=0, state="submitted"))
    for kind, data in (
        ("unknown", {"custom_data": {"tenant_id": tenant_id}}),
        ("transaction.completed", {"subscription_id": "sub_" + tenant_id}),
        ("customer.updated", {"id": "ctm_" + tenant_id}),
        ("subscription.created", {"transaction_id": "txn_" + tenant_id}),
        ("transaction.completed", {"items": [{"price": {"description": "JM usage batch " + batch_id}}]}),
        ("transaction.completed", {"items": [{"price": {"custom_data": {"batch_id": batch_id}}}]}),
    ):
        assert await store.insert_billing_event(str(uuid4()), {"event_type": kind, "data": data})
    return tenant_id


async def snapshot(store: PostgresStore) -> dict[str, set[tuple]]:
    async with store.sessions() as session:
        return {table.name: {tuple(row) for row in await session.execute(select(*table.primary_key.columns))}
                for table in metadata.sorted_tables}


@pytest.mark.parametrize("engine_enabled", [False, True], ids=["paused", "enabled"])
def test_erases_only_requested_tenant_and_replays_backup(
    migrated_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    engine_enabled: bool,
) -> None:
    monkeypatch.setenv("BRAIN_ENGINE_ENABLED", str(engine_enabled).lower())
    caplog.set_level(logging.INFO, logger="jm_hosted.storage.postgres")
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", "sqlite:///" + (tmp_path / "journal.db").as_posix())
    assert purge.main(["init-journal"]) == 0
    restored = tmp_path / "restore.db"
    store = PostgresStore(migrated_url)

    async def seed() -> tuple[str, str, dict[str, set[tuple]]]:
        await store.insert_billing_event("unbound", {"event_type": "unknown", "data": {}})
        survivor = await populate(store)
        expected = await snapshot(store)
        assert all(expected.values()), (
            "Seed a row for every product table: "
            + ", ".join(name for name, keys in expected.items() if not keys)
        )
        target = await populate(store)
        assert not await tenant.run_purge(store, survivor)
        assert await store.key_by_hash(target)
        await store.close()
        return survivor, target, expected

    survivor, target, expected = asyncio.run(seed())
    with sqlite3.connect(tmp_path / "jm.db") as source, sqlite3.connect(restored) as backup:
        source.backup(backup)
    assert purge.main(["request", target]) == 0
    counts = [record.__dict__["deleted_counts"] for record in caplog.records if "deleted_counts" in record.__dict__]
    expected_counts = {name: len(keys) for name, keys in expected.items()}
    if not engine_enabled:
        # The paused application cannot count rows removed by FK cascades.
        # The snapshots below still verify every queue table after deletion and replay.
        for table in (brain_jobs, brain_jobs_archive, brain_sources, brain_scan_budget, brain_scan_keys):
            del expected_counts[table.name]
    expected_counts["billing_events"] -= 1  # the unbound event is shared and survives
    expected_counts["entity_erasure_barriers"] = 0  # Migration 035 table, unseeded by populate().
    assert counts == [expected_counts]
    assert purge.main(["request", target]) == 0
    assert purge.main(["run-due"]) == 0

    async def check(url: str) -> None:
        current = PostgresStore(url)
        assert await snapshot(current) == expected
        assert await current.key_by_hash(target) is None
        assert await current.key_by_hash(survivor) is not None
        assert not await current.insert_billing_event("late", {"data": {"subscription_id": "sub_" + target}})
        assert not await current.deletion_journal().queued(replay=False)
        assert await current.deletion_journal().queued(replay=True) == [target]
        await current.close()

    asyncio.run(check(migrated_url))
    restored_url = "sqlite:///" + restored.as_posix()
    monkeypatch.setenv("DATABASE_URL", restored_url)

    async def check_restored_access() -> None:
        current = PostgresStore(restored_url)
        assert await current.tenant(target) is not None  # pre-request backup
        assert await current.key_by_hash(target) is None
        await current.close()

    asyncio.run(check_restored_access())
    assert purge.main(["replay"]) == 0
    assert [r.__dict__["deleted_counts"] for r in caplog.records if r.__dict__.get("replay")] == [expected_counts]
    assert purge.main(["replay"]) == 0
    asyncio.run(check(restored_url))


def test_failed_transaction_retries_without_losing_request(
    migrated_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="jm_hosted.storage.postgres")
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", "sqlite:///" + (tmp_path / "journal.db").as_posix())

    async def exercise() -> None:
        store = PostgresStore(migrated_url)
        journal = store.deletion_journal()
        await journal.initialize()
        target = await populate(store)
        before = await snapshot(store)
        async with store.engine.begin() as conn:
            await conn.execute(text("CREATE TRIGGER fail_purge BEFORE DELETE ON tenants "
                                    "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"))
        with pytest.raises(DBAPIError):
            await tenant.delete_tenant(store, target)
        assert await journal.queued(replay=False) == [target]
        assert await store.key_by_hash(target) is None
        assert await snapshot(store) == before
        assert await purge.run_queue(store, replay=False) == 1
        assert all("deleted_counts" not in record.__dict__ for record in caplog.records)
        async with store.engine.begin() as conn:
            await conn.execute(text("DROP TRIGGER fail_purge"))
        assert await purge.run_queue(store, replay=True) == 0
        assert await journal.queued(replay=False) == [target]
        assert await purge.run_queue(store, replay=False) == 0
        assert not await journal.queued(replay=False)
        assert not any((await snapshot(store)).values())
        await store.close()

    asyncio.run(exercise())


def test_missing_config_or_colocated_journal_fails_closed_and_fresh_file_created(
    migrated_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("JM_PURGE_JOURNAL_URL", raising=False)
    with pytest.raises(RuntimeError, match="independent"):
        purge.main(["replay"])
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", migrated_url)
    with pytest.raises(ValueError, match="separate"):
        purge.main(["init-journal"])
    path = tmp_path / "new-volume" / "missing.db"
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", "sqlite:///" + path.as_posix())
    with caplog.at_level(logging.WARNING):
        assert purge.main(["replay"]) == 0
    assert path.exists()
    with sqlite3.connect(path) as database:
        tables = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"jm_erasure_requests", "jm_erasure_bindings"} <= tables
    assert "First boot: created missing JM erasure journal" in caplog.text
    caplog.clear()
    assert purge.main(["replay"]) == 0
    assert "First boot: created missing JM erasure journal" not in caplog.text


def test_nonempty_wrong_journal_schema_fails_closed(
    migrated_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "wrong.db"
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", "sqlite:///" + path.as_posix())
    with pytest.raises(ValueError, match="schema is invalid"):
        purge.main(["replay"])


@pytest.mark.parametrize(("command", "module"), [("start-api", "uvicorn"), ("start-worker", "jm_hosted.worker")])
def test_service_launch_requires_successful_restore_replay(
    command: str, module: str, migrated_url: str, api_environment: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", "sqlite:///" + (tmp_path / "journal.db").as_posix())
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    launches: list[list[str]] = []

    def launch(executable: str, argv: list[str]) -> None:
        assert executable == sys.executable
        launches.append(argv)
        raise SystemExit(0)

    monkeypatch.setattr(purge.os, "execv", launch)
    with pytest.raises(SystemExit) as first_launch:
        purge.main([command])
    assert first_launch.value.code == 0
    assert len(launches) == 1
    launches.clear()
    assert purge.main(["init-journal"]) == 0

    async def restore_completed_request() -> None:
        store = PostgresStore(migrated_url)
        target = await populate(store)
        journal = store.deletion_journal()
        await journal.request(target)
        await journal.complete(target)  # restored product contains an already-erased tenant
        async with store.engine.begin() as conn:
            await conn.execute(text("CREATE TRIGGER fail_replay BEFORE DELETE ON tenants "
                                    "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"))
        await store.close()

    asyncio.run(restore_completed_request())
    assert purge.main([command]) == 1
    assert not launches
    with sqlite3.connect(tmp_path / "jm.db") as database:
        database.execute("DROP TRIGGER fail_replay")
    with pytest.raises(SystemExit) as launched:
        purge.main([command])
    assert launched.value.code == 0
    assert len(launches) == 1 and launches[0][:3] == [sys.executable, "-m", module]
    if command == "start-api":
        assert "--no-access-log" in launches[0]
    with sqlite3.connect(tmp_path / "jm.db") as database:
        assert database.execute("SELECT count(*) FROM tenants").fetchone() == (0,)


@asynccontextmanager
async def race_store(dialect: str, sqlite_url: str) -> AsyncIterator[PostgresStore]:
    if dialect == "sqlite":
        store = PostgresStore(sqlite_url)
        try:
            yield store
        finally:
            await store.close()
        return
    test_url = os.environ.get("JM_PURGE_TEST_POSTGRES_URL")
    if not test_url:
        pytest.skip("Set JM_PURGE_TEST_POSTGRES_URL for PostgreSQL concurrency checks")
    url = async_url(test_url)
    schema_name = "jm_purge_test_" + uuid4().hex
    admin = create_async_engine(url)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    try:
        engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema_name}})
        store = PostgresStore(test_url, engine=engine)
        try:
            async with engine.begin() as conn:
                assert await conn.scalar(text("SELECT current_schema()")) == schema_name
                await conn.run_sync(metadata.create_all)
                await conn.run_sync(event_binding_index.create)
            yield store
        finally:
            await store.close()
    finally:
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema_name}" CASCADE'))
        await admin.dispose()


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
@pytest.mark.parametrize("first", ["intake", "purge"])
def test_concurrent_provider_intake(dialect: str, first: str, migrated_url: str,
                                    tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import jm_hosted.storage.postgres as repository
    import jm_hosted.storage.purge as erasure

    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", "sqlite:///" + (tmp_path / "journal.db").as_posix())

    async def exercise() -> None:
        async with race_store(dialect, migrated_url) as store:
            journal = store.deletion_journal()
            await journal.initialize()
            target = await populate(store)
            first_locked, second_attempted, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
            original_lock = erasure.lock_billing_intake

            async def synchronized_lock(session, *, purge: bool) -> None:
                if purge == (first == "purge"):
                    await original_lock(session, purge=purge)
                    first_locked.set()
                    await release.wait()
                else:
                    second_attempted.set()
                    await original_lock(session, purge=purge)

            monkeypatch.setattr(repository, "lock_billing_intake", synchronized_lock)
            monkeypatch.setattr(erasure, "lock_billing_intake", synchronized_lock)
            event = {"event_type": "transaction.completed", "data": {"customer_id": "ctm_" + target}}
            intake = store.insert_billing_event("raced", event)
            deletion = store.delete(target)
            first_task = asyncio.create_task(intake if first == "intake" else deletion)
            await first_locked.wait()
            second_task = asyncio.create_task(deletion if first == "intake" else intake)
            await second_attempted.wait()
            release.set()
            results = await asyncio.gather(first_task, second_task)
            assert results == ([True, None] if first == "intake" else [None, False])
            async with store.sessions() as session:
                assert not (await session.execute(select(billing_events))).all()
            assert not any((await snapshot(store)).values())

    asyncio.run(asyncio.wait_for(exercise(), timeout=60))
