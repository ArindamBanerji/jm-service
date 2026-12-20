"""Tenant-scoped trigger policy for connector-event Dream cycles."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from .enrichment import DreamEnrichmentWorker


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


class DreamScheduler:
    """Run enrichment after 50 events or one hour, whichever comes first."""

    def __init__(self, worker: DreamEnrichmentWorker, *, tenant_id: str | None = None,
                 event_threshold: int = 50, interval_seconds: int = 3600,
                 clock: Callable[[], datetime] = _utc_now) -> None:
        if event_threshold < 1 or interval_seconds < 1:
            raise ValueError("Dream scheduler thresholds must be positive")
        self.worker = worker
        self.tenant_id = tenant_id or worker.tenant_id
        self.event_threshold = event_threshold
        self.interval = timedelta(seconds=interval_seconds)
        self.clock = clock
        self.created_at = clock()
        self.last_run: datetime | None = None
        self.pending_events = 0
        self.events_processed = 0
        self.entities_enriched = 0
        self.patterns_found = 0

    def enqueue(self, events: Iterable[Mapping[str, Any]]) -> int:
        added = self.worker.enqueue(events)
        self.pending_events += added
        return added

    def notify_events(self, count: int) -> None:
        self.pending_events += max(0, int(count))

    def due(self, now: datetime | None = None) -> bool:
        current = now or self.clock()
        return self.pending_events >= self.event_threshold or current - (self.last_run or self.created_at) >= self.interval

    def run_if_due(self, *, force: bool = False, events: Iterable[Mapping[str, Any]] | None = None) -> dict[str, Any] | None:
        if not force and not self.due():
            return None
        result = self.worker.run_cycle(events)
        self.last_run = self.clock()
        self.events_processed += int(result["events_processed"])
        self.entities_enriched += int(result["entities_enriched"])
        self.patterns_found += int(result["patterns_found"])
        self.pending_events = max(0, self.pending_events - int(result["events_processed"]))
        return self.status()

    def trigger(self, events: Iterable[Mapping[str, Any]] | None = None) -> dict[str, Any]:
        result = self.run_if_due(force=True, events=events)
        return result if result is not None else self.status()

    def status(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id, "last_run": self.last_run.isoformat() if self.last_run else None,
            "queue_depth": self.worker.queue_depth, "pending_events": self.pending_events,
            "events_processed": self.events_processed, "entities_enriched": self.entities_enriched,
            "patterns_found": self.patterns_found,
            "skipped_closed": bool(self.worker.stats.skipped_closed),
            "event_threshold": self.event_threshold, "interval_seconds": int(self.interval.total_seconds()),
            "due": self.due(), "worker": self.worker.status(),
        }


__all__ = ["DreamScheduler"]
