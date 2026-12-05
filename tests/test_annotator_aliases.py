"""Durable annotator attribution on upgrades, restarts and concurrent writes."""
import asyncio
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from db.models import Annotator, AnnotatorAlias, Base, Domain, Engine, LabelLog
from safety.preprocessor import aliases_for_session
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine


def _restart_worker(url: str, names: list[str]) -> list[str]:
    async def run() -> list[str]:
        engine = create_async_engine(url)
        try:
            async with async_sessionmaker(engine).begin() as session:
                aliases = await aliases_for_session(session, "tenant", names)
                return [aliases.alias(name) for name in names]
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_restart_without_configured_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DLJ_ANNOTATOR_SALT_KEY", raising=False)
    monkeypatch.delenv("WEBHOOK_ENCRYPTION_KEY", raising=False)
    url = f"sqlite+aiosqlite:///{(tmp_path / 'restart.db').as_posix()}"

    async def initialize() -> None:
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(initialize())
    for names, expected in [(["first", "second"], [1, 2]), (["third", "second", "first"], [3, 2, 1])]:
        with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as worker:
            assert worker.submit(_restart_worker, url, names).result(timeout=60) == [
                f"Annotator A{code}" for code in expected]


@pytest.mark.anyio
async def test_concurrent_tenant_allocation(db_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DLJ_ANNOTATOR_SALT_KEY", "test-master")
    sessions = async_sessionmaker(db_engine)

    async def allocate(tenant: str, name: str) -> str:
        async with sessions.begin() as session:
            return (await aliases_for_session(session, tenant, [name])).alias(name)

    same, other, repeat = await asyncio.gather(
        allocate("one", "shared"), allocate("one", "other"), allocate("one", "shared"))
    assert same == repeat
    assert {same, other} == {"Annotator A1", "Annotator A2"}
    async with sessions.begin() as session:
        foreign = await aliases_for_session(session, "two", ["shared"])
        assert foreign.alias("shared") == "Annotator A1"
        aliases = await aliases_for_session(session, "one", ["shared"])
        assert aliases.alias("shared") == same
        mappings = (await session.scalars(select(AnnotatorAlias))).all()
        assert len(mappings) == len({row.digest for row in mappings}) == 3

    monkeypatch.setenv("DLJ_ANNOTATOR_SALT_KEY", "changed")
    with pytest.raises(HTTPException) as failure:
        await allocate("one", "shared")
    assert failure.value.status_code == 503
    monkeypatch.setenv("DLJ_ANNOTATOR_SALT_KEY", "test-master")
    assert await allocate("one", "shared") == same


@pytest.mark.anyio
@pytest.mark.parametrize("source", [LabelLog, Engine, Annotator])
async def test_reserves_legacy_aliases_and_rolls_back(
    db_engine: AsyncEngine, source: type[LabelLog | Engine | Annotator],
) -> None:
    sessions = async_sessionmaker(db_engine)
    async with sessions.begin() as session:
        session.add(Domain(domain_id="project", tenant_id="one", domain_name="Project", config_json={}))
        await session.flush()
        fields = {"domain_id": "project", "tenant_id": "one", "annotator_id": "Annotator A1"}
        if source is LabelLog:
            session.add(LabelLog(**fields, label_id="historical", factors_json={}))
        elif source is Engine:
            session.add(Engine(**fields, state_json={}))
        else:
            session.add(Annotator(**fields))

    async with sessions() as session:
        aliases = await aliases_for_session(session, "one", ["rolled-back"])
        assert aliases.alias("rolled-back") == "Annotator A2"
        await session.flush()
        await session.rollback()
        async with session.begin():
            aliases = await aliases_for_session(session, "one", ["Annotator A1", "new"])
            assert aliases.alias("Annotator A1") == "Annotator A2"
            assert aliases.alias("new") == "Annotator A3"
            historical: Base = (await session.scalars(select(source))).one()
            assert isinstance(historical, (LabelLog, Engine, Annotator))
            assert historical.annotator_id == "Annotator A1"
            foreign = await aliases_for_session(session, "two", ["new"])
            assert foreign.alias("new") == "Annotator A1"
