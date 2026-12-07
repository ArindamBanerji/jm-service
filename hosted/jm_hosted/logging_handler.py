"""Best-effort buffered PostgreSQL logging for the hosted service."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any

from sqlalchemy import delete, insert, select

from jm_hosted.db.models import log_entries
from jm_hosted.storage.postgres import PostgresStore


class PostgresLogHandler(logging.Handler):
    def __init__(self, store: PostgresStore, *, batch_size: int = 50,
                 interval: float = 10.0) -> None:
        super().__init__()
        self.store = store
        self.batch_size = batch_size
        self.interval = interval
        self._loop = asyncio.get_running_loop()
        self._buffer_lock = Lock()
        self._buffer: list[dict[str, Any]] = []
        self._tasks: set[asyncio.Task[None]] = set()
        self._closing = False
        self._timer: asyncio.TimerHandle | None = self._loop.call_later(interval, self._tick)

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
                self._buffer.append(row)
                ready = len(self._buffer) >= self.batch_size
            if ready:
                self._loop.call_soon_threadsafe(self._schedule_flush)
        except Exception:
            pass

    def _tick(self) -> None:
        if not self._closing:
            self._schedule_flush()
            self._timer = self._loop.call_later(self.interval, self._tick)

    def _schedule_flush(self) -> None:
        with self._buffer_lock:
            rows, self._buffer = self._buffer, []
        if rows:
            task = self._loop.create_task(self._write(rows))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _write(self, rows: list[dict[str, Any]]) -> None:
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            old_ids = select(log_entries.c.id).where(log_entries.c.received_at < cutoff).order_by(
                log_entries.c.received_at).limit(1000)
            async with self.store.sessions.begin() as session:
                await session.execute(delete(log_entries).where(log_entries.c.id.in_(old_ids)))
                await session.execute(insert(log_entries), rows)
        except Exception:
            pass

    async def aclose(self) -> None:
        self._closing = True
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._schedule_flush()
        if self._tasks:
            await asyncio.gather(*tuple(self._tasks), return_exceptions=True)
        super().close()

    def close(self) -> None:
        if not self._closing:
            self._closing = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            try:
                self._loop.call_soon_threadsafe(self._schedule_flush)
            except RuntimeError:
                pass
        super().close()
