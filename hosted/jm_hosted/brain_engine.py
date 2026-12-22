"""In-process leased job runner shared by standalone and combined FastAPI lifespans."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from fastapi import FastAPI, HTTPException
from sqlalchemy import func, select, update

from jm_hosted.brain_scans import execute_scan
from jm_hosted.db.models import brain_jobs as jobs, expertise_scans as scans
from jm_hosted.storage.brain_queue import ADAPTER_LIMITS, BrainQueue, Job
from jm_hosted.timing import server_now

log = logging.getLogger(__name__)


class BrainEngine:
    poll_interval = 5.0
    max_concurrent = 3
    max_concurrent_per_tenant = 1
    heartbeat_interval = 10.0
    stale_threshold = 60.0
    schedule_interval = 60.0

    def __init__(self, app: FastAPI, queue: BrainQueue) -> None:
        self.app = app
        self.queue = queue
        settings = getattr(app.state, "settings", None)
        if settings is not None:
            self.max_concurrent = settings.brain_max_concurrent
            self.max_concurrent_per_tenant = min(settings.brain_max_concurrent_per_tenant, self.max_concurrent)
        self.last_schedule: datetime | None = None
        self.last_poll: datetime | None = None
        self.last_heartbeat: datetime | None = None
        self.signal = asyncio.Event()
        self.draining = asyncio.Event()
        self.stopped = asyncio.Event()
        self.tasks: dict[str, tuple[Job, asyncio.Task[None]]] = {}
        self.loops: list[asyncio.Task[None]] = []

    def wake(self) -> None:
        self.signal.set()

    async def enqueue(self, tenant: str, kind: str, *, dedup_key: str, priority: int = 5) -> str:
        job_id = await self.queue.enqueue(tenant, kind, dedup_key=dedup_key, priority=priority)
        self.wake()
        return job_id

    async def _poll(self) -> None:
        while not self.draining.is_set() and len(self.tasks) < self.max_concurrent:
            job = await self.queue.claim(self.max_concurrent, self.max_concurrent_per_tenant)
            if job is None:
                break
            task = asyncio.create_task(self._execute(job))
            self.tasks[job["lease_token"]] = job, task
        self.last_poll = server_now()

    async def _execute(self, job: Job) -> None:
        try:
            if job["job_type"] == "scan":
                await asyncio.wait_for(
                    execute_scan(self.app, self.queue, job, self.stale_threshold), timeout=120
                )
            else:
                async with self.queue.write() as session:
                    if not await self.queue.finish(session, job, self.stale_threshold):
                        return
                    if job["job_type"] == "archive_old_jobs":
                        await self.queue.archive(session, job["tenant_id"])
                    elif job["job_type"] == "cleanup_stale_hints":
                        await session.execute(
                            update(scans)
                            .filter_by(tenant_id=job["tenant_id"])
                            .where(scans.c.expires_at <= server_now(), scans.c.status != "expired")
                            .values(payload=None, replay_binding=None, status="expired")
                        )
        except Exception as error:
            # A remote call with unknown delivery cannot safely be repeated.
            terminal = (
                job["adapter"] in ADAPTER_LIMITS
                or isinstance(error, HTTPException)
                and error.status_code < 500
            )
            try:
                reason = "handler_failed"
                if isinstance(error, HTTPException):
                    reason = {403: "authorization_changed", 404: "source_unavailable",
                              409: "context_changed", 410: "source_unavailable",
                              429: "capacity_exhausted", 503: "extractor_unavailable"}.get(error.status_code, reason)
                await self.queue.fail(job, self.stale_threshold, terminal=terminal, reason=reason)
            except Exception:
                log.warning("Brain job acknowledgement unavailable; lease recovery pending")
        finally:
            self.tasks.pop(job["lease_token"], None)
            self.wake()

    async def _heartbeat(self) -> None:
        for job, task in list(self.tasks.values()):
            if not await self.queue.heartbeat(job, self.stale_threshold):
                task.cancel()
        await self.queue.recover(self.stale_threshold)
        self.last_heartbeat = server_now()

    async def status(self) -> dict[str, Any]:
        """Aggregate lease counts across replicas and report this scheduler's heartbeat."""
        now = server_now()
        stale_before = now - timedelta(seconds=self.stale_threshold)
        schedule_before = now - timedelta(seconds=self.schedule_interval + self.stale_threshold)
        query = select(
            func.count().filter(jobs.c.status == "running"),
            func.count().filter(jobs.c.status == "pending"),
            func.count().filter(jobs.c.status == "running", jobs.c.heartbeat_at <= stale_before),
        ).where(jobs.c.status.in_(("pending", "running")))
        async with self.queue.store.sessions() as session:
            running, queued, stale = (await session.execute(query)).one()
        return {
            "healthy": bool(self.loops and all(not loop.done() for loop in self.loops)
                            and self.last_poll and self.last_poll > stale_before
                            and self.last_heartbeat and self.last_heartbeat > stale_before
                            and self.last_schedule and self.last_schedule > schedule_before),
            "last_schedule": self.last_schedule.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if self.last_schedule else None,
            "last_poll": self.last_poll.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if self.last_poll else None,
            "running_jobs": running,
            "queue_depth": queued,
            "stale_count": stale,
            "last_heartbeat": self.last_heartbeat.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if self.last_heartbeat else None,
        }

    async def _schedule(self) -> None:
        now = server_now()
        async with self.queue.write() as session:
            active = (
                await session.scalars(
                    select(scans.c.tenant_id)
                    .where(scans.c.status.in_(("pending", "ready")), scans.c.expires_at <= now)
                    .distinct()
                )
            ).all()
            archival = (
                await session.scalars(
                    select(jobs.c.tenant_id).where(jobs.c.completed_at < now - timedelta(days=7)).distinct()
                )
            ).all()
        for tenant in active:
            await self.enqueue(
                tenant, "cleanup_stale_hints", dedup_key=now.strftime("%Y%m%d%H%M"), priority=7
            )
        for tenant in archival:
            await self.enqueue(tenant, "archive_old_jobs", dedup_key=now.strftime("%Y%m%d%H%M"), priority=9)

        self.last_schedule = server_now()

    async def _loop(
        self,
        action: Callable[[], Awaitable[None]],
        interval: float,
        *,
        polling: bool = False,
        heartbeats: bool = False,
    ) -> None:
        delay = interval
        stop = self.stopped if heartbeats else self.draining
        while not stop.is_set():
            try:
                if polling:
                    # Local wakeups reduce latency. Polling also discovers work inserted by other replicas;
                    # LISTEN/NOTIFY is an optional optimization, never required for delivery.
                    self.signal.clear()
                await action()
                delay = interval
            except Exception:
                log.warning("BrainEngine %s unavailable; retrying", action.__name__)
                delay = random.uniform(interval, min(max(interval, delay * 3), 60))
            try:
                await asyncio.wait_for((self.signal if polling else stop).wait(), delay)
            except TimeoutError:
                pass

    async def start(self) -> None:
        if self.loops:
            return
        self.last_poll = self.last_heartbeat = self.last_schedule = None
        self.draining.clear()
        self.stopped.clear()
        try:
            await self.queue.recover(self.stale_threshold)
        except Exception:
            log.warning("Initial BrainEngine recovery deferred")
        self.loops = [
            asyncio.create_task(self._loop(self._poll, self.poll_interval, polling=True)),
            asyncio.create_task(self._loop(self._schedule, self.schedule_interval)),
            asyncio.create_task(self._loop(self._heartbeat, self.heartbeat_interval, heartbeats=True)),
        ]

    async def stop(self) -> None:
        if not self.loops:
            return
        poll, scheduler, heartbeat = self.loops
        self.draining.set()
        self.wake()
        try:
            async with asyncio.timeout(30):
                await asyncio.gather(poll, scheduler)
                active = [task for _, task in self.tasks.values()]
                if active:
                    await asyncio.gather(*active, return_exceptions=True)
                self.stopped.set()
                await heartbeat
        except TimeoutError:
            log.warning("BrainEngine drain deadline reached; unfinished leases will expire")
        finally:
            self.stopped.set()
            remaining = [*self.loops, *(task for _, task in self.tasks.values())]
            # A normal drain has already completed every task.
            for task in remaining:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*remaining, return_exceptions=True)
            self.loops.clear()
