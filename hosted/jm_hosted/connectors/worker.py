"""Polling worker for connector batches."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
import hashlib
import json
import time
from typing import Any

from .base import ConnectorBase, RawEvent
from .resolution import ResolutionPipeline, ResolutionResult


@dataclass
class InMemoryEntityStore:
    """Small persistence seam used by the scaffold and unit tests."""

    entities: dict[str, dict[str, Any]] = field(default_factory=dict)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)

    def upsert(self, entity: Mapping[str, Any]) -> None:
        self.entities[str(entity["id"])] = dict(entity)

    def add_timeline(self, event: Mapping[str, Any]) -> None:
        if not any(row.get("event_id") == event.get("event_id") for row in self.timeline):
            self.timeline.append(dict(event))

    def add_link(self, link: Mapping[str, Any]) -> None:
        if not any(all(row.get(key) == link.get(key) for key in ("source_entity_id", "target_entity_id", "link_type"))
                   for row in self.links):
            self.links.append(dict(link))


@dataclass
class WorkerStats:
    processed: int = 0
    skipped_duplicates: int = 0
    errors: int = 0
    error_messages: list[str] = field(default_factory=list)


class ConnectorWorker:
    """Run ``poll → normalize → resolve → persist`` with event isolation."""

    def __init__(
        self,
        connector: ConnectorBase,
        resolver: ResolutionPipeline | None = None,
        *,
        poll_interval_seconds: float = 60.0,
        store: InMemoryEntityStore | None = None,
        apply_entity: Callable[[Mapping[str, Any]], Any] | None = None,
    ) -> None:
        if poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        self.connector = connector
        self.resolver = resolver or ResolutionPipeline()
        self.poll_interval_seconds = poll_interval_seconds
        self.store = store or InMemoryEntityStore()
        self.apply_entity = apply_entity
        self.seen_event_ids: set[str] = set()
        self.cursor: str | None = None
        self.stats = WorkerStats()

    def run_once(self, *, cursor: str | None = None, limit: int = 100) -> WorkerStats:
        batch = self.connector.poll(cursor=cursor if cursor is not None else self.cursor, limit=limit)
        self.process_batch(batch)
        if batch:
            self.cursor = self._event_id(batch[-1])
        return self.stats

    def run_forever(
        self,
        *,
        stop: Callable[[], bool] | None = None,
        limit: int = 100,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Poll until ``stop`` returns true; useful for a dedicated worker process."""
        should_stop = stop or (lambda: False)
        while not should_stop():
            self.run_once(limit=limit)
            if not should_stop():
                sleep(self.poll_interval_seconds)

    def process_batch(self, batch: Iterable[RawEvent]) -> WorkerStats:
        for index, raw_event in enumerate(batch):
            event_id = f"batch-item-{index}"
            if event_id in self.seen_event_ids:
                self.stats.skipped_duplicates += 1
                continue
            try:
                event_id = self._event_id(raw_event)
                if event_id in self.seen_event_ids:
                    self.stats.skipped_duplicates += 1
                    continue
                normalized = self.connector.normalize(raw_event)
                result = self.resolver.resolve(normalized)
                self._persist(normalized, result, event_id)
                self.seen_event_ids.add(event_id)
                self.stats.processed += 1
            except Exception as exc:  # one malformed provider event must not stop a batch
                self.stats.errors += 1
                self.stats.error_messages.append(f"{event_id}: {exc}")
        return self.stats

    def _persist(self, normalized: Mapping[str, Any], result: ResolutionResult, event_id: str) -> None:
        entity = self.resolver.entities[result.entity_id]
        self.store.upsert(entity)
        if self.apply_entity is not None:
            self.apply_entity(entity)
        # A target may arrive after its source association.  The resolver
        # replays those pending associations, so persist the complete set.
        for link in self.resolver.links:
            self.store.add_link(link)
        timeline = normalized.get("timeline")
        if timeline:
            row = dict(timeline)
            row["event_id"] = event_id
            row["entity_id"] = result.entity_id
            self.store.add_timeline(row)

    @staticmethod
    def _event_id(raw_event: Mapping[str, Any]) -> str:
        explicit = raw_event.get("event_id")
        if explicit:
            return str(explicit)
        payload = json.dumps(dict(raw_event), sort_keys=True, default=str).encode("utf-8")
        return "sha256:" + hashlib.sha256(payload).hexdigest()

    def health(self) -> dict[str, Any]:
        status = self.connector.health()
        status.update({"worker_processed": self.stats.processed,
                       "worker_errors": self.stats.errors,
                       "worker_skipped_duplicates": self.stats.skipped_duplicates,
                       "poll_interval_seconds": self.poll_interval_seconds})
        return status
