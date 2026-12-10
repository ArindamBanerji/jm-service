import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import event

from jm_hosted.logging_handler import PostgresLogHandler
from tests.test_concurrency import pg_schema
from tests.test_logging_handler import _record, _count


@pytest.mark.asyncio
async def test_stalled_log_writer_is_bounded(db_client, monkeypatch):
    store = db_client.app.state.store
    handler = PostgresLogHandler(store, batch_size=2, capacity=8, shutdown_timeout=.05)
    started = asyncio.Event()
    checkouts = []
    def checkout(*args):
        checkouts.append(1)
    event.listen(store.engine.sync_engine, "checkout", checkout)
    async def stall(rows):
        assert len(rows) == 2
        async with store.engine.connect():
            started.set()
            await asyncio.Event().wait()
    monkeypatch.setattr(handler, "_write", stall)
    try:
        handler.emit(_record(0))
        handler.emit(_record(1))
        await asyncio.wait_for(started.wait(), 1)
        with ThreadPoolExecutor(max_workers=4) as threads:
            list(threads.map(lambda i: handler.emit(_record(i)), range(1000)))
        assert len(handler._buffer) == 8
        assert handler.dropped == 992
        assert checkouts == [1]
        await asyncio.wait_for(handler.aclose(), .5)
        await asyncio.gather(handler._task, return_exceptions=True)
        assert handler.dropped == 1002
    finally:
        event.remove(store.engine.sync_engine, "checkout", checkout)
        await handler.aclose()


@pytest.mark.asyncio
async def test_timer_drains_partial_batch(db_client):
    store = db_client.app.state.store
    handler = PostgresLogHandler(store, batch_size=50, interval=.02)
    try:
        handler.emit(_record(0))
        async with asyncio.timeout(2):
            while not await _count(store):
                await asyncio.sleep(.01)
        assert handler.dropped == 0
    finally:
        await handler.aclose()

@pytest.mark.asyncio
async def test_postgres_writer_uses_separate_pool(pg_schema):
    store = pg_schema.store()
    handler = PostgresLogHandler(store)
    try:
        assert handler._engine is not None
        assert handler._engine.pool is not store.engine.pool
        checkouts = []
        def request_checkout(*args):
            checkouts.append(1)
        event.listen(store.engine.sync_engine, "checkout", request_checkout)
        handler.emit(_record(1))
        await handler.aclose()
        assert checkouts == []
        assert await _count(store) == 1
    finally:
        await handler.aclose()
        await store.close()
