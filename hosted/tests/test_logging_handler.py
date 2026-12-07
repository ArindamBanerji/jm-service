"""Buffered app logging writes and failure isolation."""
import asyncio
import logging

import pytest
from sqlalchemy import func, select

from jm_hosted.db.models import log_entries
from jm_hosted.logging_handler import PostgresLogHandler


def _record(index: int) -> logging.LogRecord:
    return logging.LogRecord("jm_hosted.test", logging.INFO, __file__, 10,
                             "event %s", (index,), None, "test_function")


async def _count(store) -> int:
    async with store.sessions() as session:
        return int((await session.execute(select(func.count()).select_from(log_entries))).scalar_one())


@pytest.mark.asyncio
async def test_pg_handler_buffers(db_client) -> None:
    store = db_client.app.state.store
    handler = PostgresLogHandler(store)
    for index in range(3):
        handler.emit(_record(index))
    assert await _count(store) == 0
    await handler.aclose()


@pytest.mark.asyncio
async def test_pg_handler_flush_on_count(db_client) -> None:
    store = db_client.app.state.store
    handler = PostgresLogHandler(store)
    for index in range(50):
        handler.emit(_record(index))
    await asyncio.sleep(0.1)
    assert await _count(store) == 50
    await handler.aclose()


@pytest.mark.asyncio
async def test_pg_handler_flush_on_close(db_client) -> None:
    store = db_client.app.state.store
    handler = PostgresLogHandler(store)
    for index in range(5):
        handler.emit(_record(index))
    handler.close()
    await asyncio.sleep(0.1)
    assert await _count(store) == 5


@pytest.mark.asyncio
async def test_pg_handler_db_failure_silent() -> None:
    class BrokenSessions:
        def begin(self):
            raise RuntimeError("db unavailable")

    class BrokenStore:
        sessions = BrokenSessions()

    handler = PostgresLogHandler(BrokenStore())  # type: ignore[arg-type]
    handler.emit(_record(1))
    await handler.aclose()
