"""Best-effort buffered PostgreSQL logging for the hosted service."""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from jm_hosted.db.models import log_entries
from jm_hosted.storage.postgres import PostgresStore


class PostgresLogHandler(logging.Handler):
    def __init__(self, store: PostgresStore, *, batch_size: int = 50,
                 interval: float = 10.0, capacity: int = 1000,
                 shutdown_timeout: float = 2.0) -> None:
        super().__init__()
        if min(batch_size, capacity, interval, shutdown_timeout) <= 0:
            raise ValueError("Log writer limits must be positive")
        self.batch_size = min(batch_size, capacity)
        self.interval = interval
        self.capacity = capacity
        self.shutdown_timeout = shutdown_timeout
        self.dropped = 0
        self.last_successful_flush: datetime | None = None
        self._loop = asyncio.get_running_loop()
        self._buffer_lock = Lock()
        self._buffer: deque[dict[str, Any]] = deque()
        self._closing = False
        self._notified = False
        self._wake = asyncio.Event()
        self._sessions = store.sessions
        self._engine: AsyncEngine | None = None
        engine = getattr(store, "engine", None)
        if engine is not None and engine.dialect.name == "postgresql":
            # Reuse the store's connection settings and listeners with a separate pool.
            self._engine = AsyncEngine(Engine(engine.pool.recreate(), engine.dialect, engine.url))
            self._sessions = async_sessionmaker(self._engine)
        self._task = self._loop.create_task(self._drain())

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("jm_hosted.logging_handler"):
            return
        try:
            row = {"severity": record.levelname, "message": self.format(record),
                   "service": "jm-service",
                   "raw": {"logger": record.name, "funcName": record.funcName,
                           "lineno": record.lineno}}
            with self._buffer_lock:
                if self._closing:
                    return
                if len(self._buffer) >= self.capacity:
                    self.dropped += 1
                    return
                self._buffer.append(row)
                if len(self._buffer) >= self.batch_size and not self._notified:
                    self._notified = True
                    self._loop.call_soon_threadsafe(self._wake.set)
        except Exception:
            pass

    async def _drain(self) -> None:
        rows: list[dict[str, Any]] = []
        try:
            while True:
                try:
                    async with asyncio.timeout(self.interval):
                        await self._wake.wait()
                except TimeoutError:
                    pass
                self._wake.clear()
                while True:
                    with self._buffer_lock:
                        if not self._buffer:
                            self._notified = False
                            if self._closing:
                                return
                            break
                        rows = [self._buffer.popleft() for _ in range(min(self.batch_size, len(self._buffer)))]
                    await self._write(rows)
                    rows = []
        finally:
            with self._buffer_lock:
                self.dropped += len(rows) + len(self._buffer)
                self._buffer.clear()
            if self._engine is not None:
                await self._engine.dispose()

    async def _write(self, rows: list[dict[str, Any]]) -> None:
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)  # TIMING-SAFE: server-owned UTC timestamp
            old_ids = select(log_entries.c.id).where(log_entries.c.received_at < cutoff).order_by(
                log_entries.c.received_at).limit(1000)
            async with self._sessions.begin() as session:
                await session.execute(delete(log_entries).where(log_entries.c.id.in_(old_ids)))
                await session.execute(insert(log_entries), rows)
            self.last_successful_flush = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        except Exception:
            with self._buffer_lock:
                self.dropped += len(rows)

    def _finish(self) -> None:
        self._wake.set()
        if not self._task.done():
            deadline = self._loop.call_later(self.shutdown_timeout, self._task.cancel)
            self._task.add_done_callback(lambda _: deadline.cancel())

    async def aclose(self) -> None:
        self.close()
        done, _ = await asyncio.wait({self._task}, timeout=self.shutdown_timeout)
        if not done:
            self._task.cancel()

    def close(self) -> None:
        """Schedule draining on the owning loop. Await aclose during application shutdown."""
        with self._buffer_lock:
            if not self._closing:
                self._closing = True
                try:
                    self._loop.call_soon_threadsafe(self._finish)
                except RuntimeError:
                    pass
        super().close()
