"""Tenant erasure, cancellation deadlines and restore using disposable DLJ stores."""
import hashlib
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import jm_service
import scheduler
from db import connection, journal_checkpoint, tenant_erasure, withdrawal
from db.models import (
    AnnotatorAlias, AnnotatorAliasRegistry, ApiKey, Base, CheckoutIntent, Domain,
    LabelContent, LabelLog, ProviderRepairQuarantine, RetainedText, TransitionLog,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def stores(tmp_path, monkeypatch):
    path = tmp_path / "product.sqlite"
    engine = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
    connection.enable_sqlite_foreign_keys(engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(connection, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(scheduler, "AsyncSessionLocal", sessions)
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(tmp_path / "independent.sqlite"))
    tenant_erasure.initialize_journal()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield sessions, path
    finally:
        await engine.dispose()


async def seed(sessions, tenant, *, cancelled_at=None, active=True):
    now = datetime.now(timezone.utc)
    async with sessions.begin() as session:
        key = ApiKey(tenant_id=tenant, tenant_name=tenant, key_hash=hashlib.sha256(tenant.encode()).hexdigest(),
                     subscription_state="cancelled" if cancelled_at else "active",
                     is_active=active, cancelled_at=cancelled_at,
                     paddle_subscription_id="sub-" + tenant)
        session.add_all([key, Domain(tenant_id=tenant, domain_id=tenant, domain_name=tenant,
                                     config_json={}),
                         AnnotatorAliasRegistry(tenant_id=tenant, salt_reference="fixture", next_code=2)])
        await session.flush()
        label = LabelLog(tenant_id=tenant, domain_id=tenant, label_id="example", factors_json={})
        session.add_all([label, AnnotatorAlias(tenant_id=tenant, digest="0" * 64, code=1)])
        await session.flush()
        session.add_all([RetainedText(label_log_id=label.id, text="fixture", created_at=now,
                                      expires_at=now + timedelta(days=90)),
                         LabelContent(label_log_id=label.id, content_type="text")])
        return key.id


def snapshot(source: Path, destination: Path):
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)


async def check_isolation(sessions):
    async with sessions() as session:
        for tenant_column in (Domain.tenant_id, LabelLog.tenant_id, AnnotatorAlias.tenant_id,
                              AnnotatorAliasRegistry.tenant_id):
            assert list(await session.scalars(select(tenant_column))) == ["other"]
        for model in (LabelContent, RetainedText):
            assert await session.scalar(select(func.count()).select_from(model)) == 1
        target_keys = list(await session.scalars(select(ApiKey).where(ApiKey.tenant_id == "target")))
        assert target_keys and all(not k.is_active and k.subscription_state == "cleaned_up" and
                                   k.recovery_token_hash is None for k in target_keys)
        assert await session.scalar(select(ApiKey.is_active).where(ApiKey.tenant_id == "other"))


@pytest.mark.anyio
async def test_authorized_request_and_pre_request_restore(stores, tmp_path, monkeypatch):
    sessions, path = stores
    key_id = await seed(sessions, "target")
    await seed(sessions, "other")
    at = datetime.now(timezone.utc) - timedelta(days=2)
    async with sessions.begin() as session:
        session.add(ApiKey(tenant_id="target", tenant_name="sibling", key_hash="1" * 64,
                           recovery_token_hash="2" * 64, subscription_state="active"))
        session.add(ProviderRepairQuarantine(tenant_id="target", key_id=key_id,
                                             quarantined_at=at, reason_code="fixture"))
        session.add(CheckoutIntent(tenant_id="target", purchaser=key_id, payer=key_id,
                                   tier="starter", expires_at=at + timedelta(days=5)))
    restored = tmp_path / "before-request.sqlite"
    snapshot(path, restored)
    for _ in range(2):
        assert await tenant_erasure.request_erasure("target", "case-1", at) == at + timedelta(days=30)
    assert await tenant_erasure.request_erasure("target", "case-2", at + timedelta(hours=1)) == at + timedelta(days=30)
    with pytest.raises(ValueError, match="different request"):
        await tenant_erasure.request_erasure("other", "case-1", at)
    await check_isolation(sessions)
    restored_engine = create_async_engine(f"sqlite+aiosqlite:///{restored.as_posix()}")
    connection.enable_sqlite_foreign_keys(restored_engine)
    restored_sessions = async_sessionmaker(restored_engine, expire_on_commit=False)
    monkeypatch.setattr(jm_service, "labeling_engine", restored_engine)
    monkeypatch.setattr(connection, "AsyncSessionLocal", restored_sessions)
    monkeypatch.setattr(jm_service, "DB_PATH", str(tmp_path / "legacy.sqlite"))
    monkeypatch.delenv("DLJ_WITHDRAWAL_JOURNAL", raising=False)
    withdrawal.initialize(withdrawal.journal_path(jm_service.DB_PATH))
    reconcile = jm_service.reconcile_withdrawals
    replay_order = []

    async def check_before_withdrawals(engine, path):
        await check_isolation(restored_sessions)
        await reconcile(engine, path)
        replay_order.append("withdrawals")

    monkeypatch.setattr(jm_service, "reconcile_withdrawals", check_before_withdrawals)
    try:
        async with restored_sessions() as session:
            assert await session.scalar(select(Domain.id).where(Domain.tenant_id == "target"))
        for _ in range(2):
            async with jm_service.app.router.lifespan_context(jm_service.app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=jm_service.app),
                                             base_url="http://fixture") as client:
                    for tenant, status in (("target", 401), ("other", 200)):
                        response = await client.get("/v1/account", headers={"X-API-Key": tenant})
                        assert response.status_code == status
        assert replay_order == ["withdrawals", "withdrawals"]
    finally:
        await restored_engine.dispose()


@pytest.mark.anyio
async def test_failed_live_transaction_is_replayed(stores, monkeypatch):
    sessions, _ = stores
    await seed(sessions, "target")
    await seed(sessions, "other")
    async def interrupted(*args):
        raise RuntimeError("simulated outage")
    with monkeypatch.context() as patch:
        patch.setattr(tenant_erasure, "erase_project_data", interrupted)
        with pytest.raises(RuntimeError, match="outage"):
            await tenant_erasure.request_erasure("target", "case", datetime.now(timezone.utc))
    assert await tenant_erasure.replay_tenant_erasures() == 1
    await check_isolation(sessions)


@pytest.mark.anyio
async def test_missing_journal_and_unknown_target(stores, tmp_path, monkeypatch, caplog):
    sessions, _ = stores
    await seed(sessions, "target")
    at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="Unknown"):
        await tenant_erasure.request_erasure("typo", "case", at)
    assert await tenant_erasure.replay_tenant_erasures() == 0
    missing = tmp_path / "missing.sqlite"
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(missing))
    with pytest.raises(sqlite3.OperationalError):
        await tenant_erasure.replay_tenant_erasures()
    assert not missing.exists()
    async with sessions() as session:
        assert await session.scalar(select(ApiKey.is_active))


@pytest.mark.anyio
async def test_erasure_write_refuses_missing_journal(stores, tmp_path, monkeypatch):
    sessions, _ = stores
    await seed(sessions, "target")
    journal = tmp_path / "fresh" / "erasures.sqlite"
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(journal))
    at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(sqlite3.OperationalError):
        await tenant_erasure.request_erasure("target", "case", at)
    assert not journal.exists()
    async with sessions() as session:
        assert await session.scalar(select(ApiKey.is_active)) is True


@pytest.mark.anyio
async def test_invalid_existing_erasure_journal_still_blocks_replay(stores, tmp_path, monkeypatch):
    journal = tmp_path / "wrong.sqlite"
    with closing(sqlite3.connect(journal)) as db, db:
        db.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(journal))
    with pytest.raises(sqlite3.OperationalError, match="schema is invalid"):
        await tenant_erasure.replay_tenant_erasures()
    with closing(sqlite3.connect(journal)) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='tenant_erasures'").fetchone() is None


@pytest.mark.anyio
@pytest.mark.parametrize("empty_file", [False, True])
async def test_first_install_requires_explicit_provisioning(tmp_path, monkeypatch, empty_file):
    product = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'fresh.sqlite').as_posix()}")
    connection.enable_sqlite_foreign_keys(product)
    async with product.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    journal = tmp_path / "journal.sqlite"
    if empty_file:
        journal.touch()
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(journal))
    monkeypatch.setattr(jm_service, "labeling_engine", product)
    monkeypatch.setattr(jm_service, "DB_PATH", str(tmp_path / "legacy.sqlite"))
    monkeypatch.delenv("DLJ_WITHDRAWAL_JOURNAL", raising=False)
    try:
        with pytest.raises(sqlite3.OperationalError):
            async with jm_service.app.router.lifespan_context(jm_service.app):
                pytest.fail("unprovisioned journal admitted")
        if empty_file:
            journal.unlink()
        tenant_erasure.initialize_journal()
        withdrawal.initialize(withdrawal.journal_path(jm_service.DB_PATH))
        async with jm_service.app.router.lifespan_context(jm_service.app):
            with closing(sqlite3.connect(journal)) as db:
                assert db.execute("SELECT count(*) FROM tenant_erasures").fetchone() == (0,)
        assert await tenant_erasure.replay_tenant_erasures(product) == 0
    finally:
        await product.dispose()


@pytest.mark.anyio
@pytest.mark.parametrize("missing_kind", ["tenant_erasures", "withdrawals"])
async def test_configured_checkpoint_auto_provisions_once_and_refuses_missing_restore(
        tmp_path, monkeypatch, missing_kind):
    product_path = tmp_path / "product.sqlite"
    product = create_async_engine(f"sqlite+aiosqlite:///{product_path.as_posix()}")
    connection.enable_sqlite_foreign_keys(product)
    async with product.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    erasure_path = tmp_path / "erasures.sqlite"
    withdrawal_path = tmp_path / "withdrawals.sqlite"
    monkeypatch.setenv("DLJ_JOURNAL_CHECKPOINT_DIR", str(tmp_path / "checkpoints"))
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(erasure_path))
    monkeypatch.setenv("DLJ_WITHDRAWAL_JOURNAL", str(withdrawal_path))
    monkeypatch.setattr(jm_service, "labeling_engine", product)
    monkeypatch.setattr(jm_service, "DB_PATH", str(tmp_path / "legacy.sqlite"))
    try:
        async with jm_service.app.router.lifespan_context(jm_service.app):
            pass
        for path in (erasure_path, withdrawal_path):
            assert path.is_file()
            assert journal_checkpoint.marker(path).is_file()
        async with jm_service.app.router.lifespan_context(jm_service.app):
            pass
        missing = erasure_path if missing_kind == "tenant_erasures" else withdrawal_path
        missing.rename(tmp_path / f"saved-{missing_kind}.sqlite")
        journal_checkpoint.marker(missing).rename(tmp_path / f"saved-{missing_kind}.checkpoint")
        with pytest.raises(sqlite3.OperationalError):
            async with jm_service.app.router.lifespan_context(jm_service.app):
                pytest.fail("restored product admitted without its journal")
        assert not missing.exists()
        assert not journal_checkpoint.marker(missing).exists()
    finally:
        await product.dispose()


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["tenant_erasures", "withdrawals"])
@pytest.mark.parametrize("state", ["legacy_file", "orphan_checkpoint"])
async def test_first_admission_handles_existing_journal_state(tmp_path, monkeypatch, kind, state):
    product_path = tmp_path / "product.sqlite"
    product = create_async_engine(f"sqlite+aiosqlite:///{product_path.as_posix()}")
    connection.enable_sqlite_foreign_keys(product)
    async with product.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    erasure_path = tmp_path / "erasures.sqlite"
    withdrawal_path = tmp_path / "withdrawals.sqlite"
    journal = erasure_path if kind == "tenant_erasures" else withdrawal_path
    monkeypatch.setenv("DLJ_JOURNAL_CHECKPOINT_DIR", str(tmp_path / "checkpoints"))
    monkeypatch.setenv("DLJ_TENANT_ERASURE_JOURNAL", str(erasure_path))
    monkeypatch.setenv("DLJ_WITHDRAWAL_JOURNAL", str(withdrawal_path))
    monkeypatch.setattr(jm_service, "labeling_engine", product)
    monkeypatch.setattr(jm_service, "DB_PATH", str(tmp_path / "legacy.sqlite"))
    try:
        if state == "legacy_file":
            ddl = (tenant_erasure._CREATE_JOURNAL_TABLE if kind == "tenant_erasures"
                   else withdrawal._CREATE_JOURNAL_TABLE)
            with closing(sqlite3.connect(journal)) as db, db:
                db.execute(ddl)
        elif kind == "tenant_erasures":
            tenant_erasure.initialize_journal()
            journal.rename(tmp_path / "saved-erasure.sqlite")
        else:
            withdrawal.initialize(journal)
            journal.rename(tmp_path / "saved-withdrawal.sqlite")
        if state == "orphan_checkpoint":
            with pytest.raises(sqlite3.OperationalError):
                async with jm_service.app.router.lifespan_context(jm_service.app):
                    pytest.fail("checkpoint without journal admitted")
            assert not journal.exists()
        else:
            async with jm_service.app.router.lifespan_context(jm_service.app):
                pass
            with closing(journal_checkpoint.open_verified(journal, kind)) as db:
                assert db.execute(f"SELECT count(*) FROM {kind}").fetchone() == (0,)
            assert journal_checkpoint.marker(journal).is_file()
    finally:
        await product.dispose()


def test_production_always_requires_journal(monkeypatch):
    for variable in ("DLJ_TENANT_ERASURE_JOURNAL", "RAILWAY_ENVIRONMENT_NAME",
                     "RAILWAY_ENVIRONMENT", "ENVIRONMENT"):
        monkeypatch.delenv(variable, raising=False)
    assert not tenant_erasure.tenant_journal_required()
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    assert tenant_erasure.tenant_journal_required()


@pytest.mark.anyio
async def test_terminal_clock_and_sibling_grace(stores):
    sessions, _ = stores
    now = datetime.now(timezone.utc)
    at = now - timedelta(days=22, seconds=2)
    key_id = await seed(sessions, "terminal", cancelled_at=now, active=False)
    await seed(sessions, "early", cancelled_at=now - timedelta(days=21))
    await seed(sessions, "mixed", cancelled_at=at)
    await seed(sessions, "old-mixed", cancelled_at=now - timedelta(days=31))
    async with sessions.begin() as session:
        session.add(TransitionLog(event_id="evt", key_id=key_id, subscription_id="sub-terminal",
                                  source="paddle", disposition="applied", occurred_at=at,
                                  old_state="active", new_state="cancelled"))
        for tenant in ("mixed", "old-mixed"):
            session.add(ApiKey(tenant_id=tenant, tenant_name="payer", key_hash=tenant.rjust(64, "1"),
                               subscription_state="active", is_active=False, reproof_required=True))
    assert await scheduler.cleanup_cancelled_tenants() == 2
    assert await scheduler.cleanup_cancelled_tenants() == 0
    assert await tenant_erasure.replay_tenant_erasures() == 1
    async with sessions() as session:
        assert set(await session.scalars(select(Domain.tenant_id))) == {"mixed", "old-mixed", "early"}
        for tenant, active in (("mixed", True), ("old-mixed", False)):
            digest = hashlib.sha256(tenant.encode()).hexdigest()
            assert await session.scalar(select(ApiKey.is_active).where(ApiKey.key_hash == digest)) is active
