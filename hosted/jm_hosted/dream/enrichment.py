"""Bounded, idempotent enrichment for already-admitted connector events."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from jm_hosted.timing import parse_timestamp
from datetime import datetime, timedelta, timezone
import hashlib
import itertools
import logging
from typing import Any
from uuid import uuid4

from jm_hosted.connectors.base import ConnectorBase, NormalizedEvent
from jm_hosted.connectors.resolution import normalized_levenshtein, normalize_email

logger = logging.getLogger("jm_hosted.dream")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp


@dataclass
class DreamCycleStats:
    """Counters for one bounded Dream cycle."""

    last_run: datetime | None = None
    events_processed: int = 0
    entities_enriched: int = 0
    patterns_found: int = 0
    candidates_created: int = 0
    implicit_outcomes: int = 0
    skipped_duplicates: int = 0
    errors: int = 0
    skipped_closed: bool = False
    queue_depth: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "last_run": self.last_run.isoformat() if self.last_run else None,
            "events_processed": self.events_processed,
            "entities_enriched": self.entities_enriched,
            "patterns_found": self.patterns_found,
            "candidates_created": self.candidates_created,
            "implicit_outcomes": self.implicit_outcomes,
            "skipped_duplicates": self.skipped_duplicates,
            "errors": self.errors,
            "skipped_closed": self.skipped_closed,
            "queue_depth": self.queue_depth,
        }


class DreamEnrichmentWorker:
    """Enrich entities from connector events without changing scored state.

    The worker intentionally owns only an in-memory projection.  A hosted
    caller can pass its tenant-scoped entity/link collections, while tests and
    connector workers can use the default collections.  Every event is marked
    processed only after its enrichment succeeds, and no cycle handles more
    than ``max_events`` events.
    """

    DECISION_SIGNALS = {"approval_given", "meeting_completed", "decision_confirmed"}

    def __init__(
        self,
        connectors: Mapping[str, ConnectorBase] | Sequence[ConnectorBase] | None = None,
        *,
        tenant_id: str | None = None,
        entities: MutableMapping[str, dict[str, Any]] | None = None,
        links: list[dict[str, Any]] | None = None,
        patterns: list[dict[str, Any]] | None = None,
        conservation_gate: Callable[..., Any] | bool | None = None,
        max_events: int = 100,
        now: Callable[[], datetime] = _utc_now,
        observation_window_days: int = 90,
        temporal_window_hours: int = 24,
    ) -> None:
        if max_events < 1 or max_events > 100:
            raise ValueError("max_events must be between 1 and 100")
        if observation_window_days < 1 or temporal_window_hours < 1:
            raise ValueError("Dream observation windows must be positive")
        self.tenant_id = tenant_id
        self.connectors = self._connector_map(connectors)
        self.entities = entities if entities is not None else {}
        self.links = links if links is not None else (patterns if patterns is not None else [])
        self.patterns = patterns if patterns is not None else self.links
        self.pending_candidates: list[dict[str, Any]] = []
        self.implicit_outcomes: list[dict[str, Any]] = []
        self.processed_event_ids: set[str] = set()
        self.cursors: dict[str, str | None] = {}
        self._queue: list[dict[str, Any]] = []
        self._candidate_keys: set[tuple[str, str]] = set()
        self._cooccurrence: dict[tuple[str, str], dict[str, Any]] = {}
        self._activity: dict[str, list[tuple[datetime, str]]] = {}
        self.held_effects: dict[str, dict[str, Any]] = {}
        self.conservation_gate = conservation_gate
        self.max_events = max_events
        self.now = now
        self.observation_window_days = observation_window_days
        self.temporal_window = timedelta(hours=temporal_window_hours)
        self.stats = DreamCycleStats()
        self.last_processed_event_ids: list[str] = []

    @staticmethod
    def _connector_map(
        connectors: Mapping[str, ConnectorBase] | Sequence[ConnectorBase] | None,
    ) -> dict[str, ConnectorBase]:
        if connectors is None:
            return {}
        if isinstance(connectors, Mapping):
            return {str(name): connector for name, connector in connectors.items()}
        return {connector.provider: connector for connector in connectors}

    @property
    def queue_depth(self) -> int:
        return len(self._queue)

    def enqueue(self, events: Iterable[Mapping[str, Any]]) -> int:
        """Append normalized events to the durable-queue seam, de-duplicated."""
        added = 0
        queued_ids = {self._event_id(event) for event in self._queue}
        for event in events:
            event_id = self._event_id(event)
            if event_id in self.processed_event_ids or event_id in queued_ids:
                continue
            self._queue.append(dict(event))
            queued_ids.add(event_id)
            added += 1
        return added

    def run_cycle(
        self,
        events: Iterable[Mapping[str, Any]] | None = None,
        *,
        gate_open: Any | None = None,
    ) -> dict[str, Any]:
        """Process queued/polled events, returning JSON-safe cycle counters."""
        current = self.now()
        cycle = DreamCycleStats(last_run=current, queue_depth=self.queue_depth)
        gate = self.conservation_gate if gate_open is None else gate_open
        if gate is not None and not callable(gate) and not self._gate_is_open(gate, None, None):
            cycle.skipped_closed = True
            self.stats = cycle
            result = cycle.as_dict()
            result["held_effects"] = list(self.held_effects.values())
            return result

        supplied: list[Mapping[str, Any]] = list(events) if events is not None else list(self._poll_connectors())
        if events is None:
            supplied = self._queue + supplied
        supplied = supplied[: self.max_events]
        handled: set[str] = set()
        seen: set[str] = set()
        self.last_processed_event_ids = []
        for raw_event in supplied:
            event_id = self._event_id(raw_event)
            if event_id in seen or event_id in handled or event_id in self.processed_event_ids:
                cycle.skipped_duplicates += 1
                continue
            seen.add(event_id)
            category = self._event_category(raw_event)
            space_id = self._event_space(raw_event)
            if gate is not None and not self._gate_is_open(gate, category, space_id):
                cycle.skipped_closed = True
                self.held_effects[event_id] = {
                    "event_id": event_id, "category": category, "space_id": space_id,
                    "status": "pending", "trigger": "category_closed", "held_at": current.isoformat(),
                }
                logger.info("Effect held: category %s closed, trigger: regime_shift", category or "unknown")
                continue
            try:
                event = self._normalize_event(raw_event)
                event_id = self._event_id(event)
                if event_id in self.processed_event_ids:
                    cycle.skipped_duplicates += 1
                    continue
                enriched, candidates, outcomes, patterns = self._process_event(event, event_id, current)
                self.processed_event_ids.add(event_id)
                self.held_effects.pop(event_id, None)
                self.last_processed_event_ids.append(event_id)
                handled.add(event_id)
                cycle.events_processed += 1
                cycle.entities_enriched += enriched
                cycle.candidates_created += candidates
                cycle.implicit_outcomes += outcomes
                cycle.patterns_found += patterns
            except (TypeError, ValueError, KeyError):
                cycle.errors += 1
        if self._queue:
            self._queue = [event for event in self._queue if self._event_id(event) not in self.processed_event_ids]
        cycle.queue_depth = self.queue_depth
        self.stats = cycle
        result = cycle.as_dict()
        result["held_effects"] = list(self.held_effects.values())
        return result

    @staticmethod
    def _event_category(event: Mapping[str, Any]) -> str | None:
        value = event.get("category") or event.get("category_id")
        timeline = event.get("timeline")
        if value is None and isinstance(timeline, Mapping):
            value = timeline.get("category") or timeline.get("category_id")
        return str(value) if value is not None else None

    @staticmethod
    def _event_space(event: Mapping[str, Any]) -> str | None:
        value = event.get("space_id") or event.get("space")
        return str(value) if value is not None else None

    def _poll_connectors(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for provider, connector in self.connectors.items():
            if len(events) >= self.max_events:
                break
            cursor = self.cursors.get(provider)
            raw_events = connector.poll(cursor=cursor, limit=self.max_events - len(events))
            for raw_event in raw_events:
                normalized = connector.normalize(raw_event)
                events.append(normalized)
                self.cursors[provider] = self._event_id(raw_event)
        return events

    def _normalize_event(self, raw_event: Mapping[str, Any]) -> NormalizedEvent:
        if raw_event.get("timeline") is not None and raw_event.get("factors") is not None:
            return dict(raw_event)
        provider = str(raw_event.get("source") or raw_event.get("provider") or "")
        connector = self.connectors.get(provider)
        if connector is None and len(self.connectors) == 1:
            connector = next(iter(self.connectors.values()))
        if connector is None:
            raise ValueError("Dream event is not normalized and has no connector")
        return connector.normalize(raw_event)

    def _process_event(self, event: Mapping[str, Any], event_id: str,
                       current: datetime) -> tuple[int, int, int, int]:
        entity_ids: list[str] = []
        candidates = 0
        for hint in self._hints(event):
            entity_id, confidence = self._match_hint(hint)
            if entity_id is not None:
                if entity_id not in entity_ids:
                    entity_ids.append(entity_id)
            elif confidence > 0.8:
                candidates += self._add_candidate(event_id, hint, confidence)
        for key in ("entity_id", "resolved_entity_id"):
            value = event.get(key)
            if value is not None and str(value) in self.entities and str(value) not in entity_ids:
                entity_ids.append(str(value))
        for value in event.get("entity_ids") or event.get("resolved_entity_ids") or []:
            if str(value) in self.entities and str(value) not in entity_ids:
                entity_ids.append(str(value))

        occurred_at = self._event_time(event, current)
        enriched = 0
        for entity_id in entity_ids:
            row = self.entities[entity_id]
            history = row.setdefault("factor_timeline", [])
            if not any(str(item.get("event_id")) == event_id for item in history):
                history.append({"event_id": event_id, "occurred_at": occurred_at.isoformat(),
                                "factors": dict(event.get("factors") or {})})
                enriched += 1
            self._activity.setdefault(entity_id, []).append((occurred_at, event_id))

        outcomes = self._add_implicit_outcome(event, event_id, entity_ids, occurred_at)
        patterns = self._discover_patterns(entity_ids, occurred_at, event_id)
        return enriched, candidates, outcomes, patterns

    @staticmethod
    def _hints(event: Mapping[str, Any]) -> list[dict[str, Any]]:
        hints: list[dict[str, Any]] = []
        for value in event.get("entity_hints") or []:
            if isinstance(value, Mapping):
                hints.append(dict(value))
            elif value:
                hints.append({"value": str(value)})
        for value in event.get("entity_candidates") or []:
            if value and not any(str(item.get("email") or item.get("value")) == str(value) for item in hints):
                hints.append({"email": str(value)})
        return hints

    def _match_hint(self, hint: Mapping[str, Any]) -> tuple[str | None, float]:
        email = normalize_email(hint.get("email"))
        name = str(hint.get("name") or hint.get("display_name") or hint.get("value") or "")
        best_id: str | None = None
        best_confidence = 0.0
        for key, row in self.entities.items():
            entity_id = str(row.get("id") or key)
            row_email = normalize_email(row.get("email"))
            metadata = row.get("metadata")
            properties = metadata.get("properties") if isinstance(metadata, Mapping) else None
            if isinstance(properties, Mapping):
                row_email = row_email or normalize_email(properties.get("email"))
            if email and row_email and email == row_email:
                return entity_id, 1.0
            row_name = str(row.get("display_name") or row.get("name") or "")
            confidence = normalized_levenshtein(name, row_name) if name and row_name else 0.0
            if confidence > best_confidence:
                best_id, best_confidence = entity_id, confidence
        if best_confidence >= 0.8:
            return best_id, best_confidence
        explicit = hint.get("confidence")
        try:
            return None, float(explicit) if explicit is not None else 0.81
        except (TypeError, ValueError):
            return None, 0.81

    def _add_candidate(self, event_id: str, hint: Mapping[str, Any], confidence: float) -> int:
        value = normalize_email(hint.get("email")) or str(hint.get("value") or hint.get("name") or "").strip().casefold()
        key = (event_id, value)
        if not value or key in self._candidate_keys:
            return 0
        self._candidate_keys.add(key)
        self.pending_candidates.append({
            "candidate_id": str(uuid4()), "source_event_id": event_id, "value": value,
            "entity_type": str(hint.get("entity_type") or "person"),
            "confidence": round(min(max(confidence, 0.0), 1.0), 4), "status": "pending",
        })
        return 1

    def _add_implicit_outcome(self, event: Mapping[str, Any], event_id: str,
                              entity_ids: Sequence[str], occurred_at: datetime) -> int:
        signal = str(event.get("event_type") or (event.get("timeline") or {}).get("event_type") or "")
        explicit = event.get("approval_given")
        if signal not in self.DECISION_SIGNALS and not explicit:
            return 0
        if any(str(row.get("source_event_id")) == event_id for row in self.implicit_outcomes):
            return 0
        self.implicit_outcomes.append({
            "source_event_id": event_id, "signal": signal or "approval_given",
            "entity_ids": list(entity_ids), "occurred_at": occurred_at.isoformat(),
            "outcome": "approve" if signal == "approval_given" or explicit else "completed",
            "verified": False, "source": str(event.get("source") or "connector"),
        })
        return 1

    def _discover_patterns(self, entity_ids: Sequence[str], occurred_at: datetime, event_id: str) -> int:
        found = 0
        for left, right in itertools.combinations(sorted(set(entity_ids)), 2):
            key = (left, right)
            evidence = self._cooccurrence.setdefault(key, {"count": 0, "event_ids": [], "first": occurred_at})
            evidence["count"] += 1
            evidence["event_ids"].append(event_id)
            evidence["last"] = occurred_at
            if evidence["count"] >= 3:
                found += self._upsert_pattern(left, right, "co_occurrence", int(evidence["count"]), evidence)

        all_ids = sorted(self._activity)
        for left, right in itertools.combinations(all_ids, 2):
            # Keep the two evidence classes distinct.  Once entities have
            # appeared in the same event, their shared-event link is the
            # stronger explanation; temporal correlation is for independent
            # activity streams.
            if (left, right) in self._cooccurrence:
                continue
            correlated = sum(
                1 for first, first_event in self._activity[left]
                for second, second_event in self._activity[right]
                if first_event != second_event and abs(first - second) <= self.temporal_window
            )
            if correlated >= 2:
                evidence = {"count": correlated, "event_ids": [], "first": occurred_at, "last": occurred_at}
                found += self._upsert_pattern(left, right, "temporal_correlation", correlated, evidence)
        return found

    def _upsert_pattern(self, left: str, right: str, pattern_type: str,
                        count: int, evidence: Mapping[str, Any]) -> int:
        existing = next((row for row in self.patterns if row.get("source_entity_id") == left and
                         row.get("target_entity_id") == right and row.get("link_type") == pattern_type), None)
        strength = round(min(1.0, count / float(self.observation_window_days)), 4)
        payload = {"source_entity_id": left, "target_entity_id": right, "link_type": pattern_type,
                   "strength": strength, "evidence_count": count,
                   "observation_window_days": self.observation_window_days,
                   "event_ids": list(evidence.get("event_ids") or []),
                   "first_observed": self._iso(evidence.get("first")),
                   "last_observed": self._iso(evidence.get("last")), "status": "candidate"}
        if existing is not None:
            existing.update(payload)
            return 0
        self.patterns.append(payload)
        if self.links is not self.patterns:
            self.links.append(payload)
        return 1

    @staticmethod
    def _event_time(event: Mapping[str, Any], fallback: datetime) -> datetime:
        value = event.get("occurred_at") or (event.get("timeline") or {}).get("created_at")
        if not isinstance(value, str):
            return fallback
        try:
            parsed = parse_timestamp(value, assume_utc=True)
        except ValueError:
            return fallback
        return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)

    @staticmethod
    def _iso(value: Any) -> str | None:
        return value.isoformat() if isinstance(value, datetime) else None

    @staticmethod
    def _event_id(event: Mapping[str, Any]) -> str:
        value = event.get("event_id") or event.get("id") or event.get("source_id")
        if value:
            return str(value)
        payload = repr(sorted((str(key), repr(value)) for key, value in event.items())).encode("utf-8")
        return "sha256:" + hashlib.sha256(payload).hexdigest()

    @staticmethod
    def _gate_is_open(gate: Any, category: str | None = None, space_id: str | None = None) -> bool:
        if gate is None:
            return True
        if callable(gate):
            try:
                value = gate(category, space_id)
            except TypeError:
                try:
                    value = gate(category)
                except TypeError:
                    value = gate()
        else:
            value = gate
        if isinstance(value, Mapping):
            value = value.get("status", value.get("open", False))
        else:
            value = getattr(value, "status", value)
        if isinstance(value, str):
            return value.upper() == "OPEN"
        return bool(value)

    def status(self) -> dict[str, Any]:
        return {
            **self.stats.as_dict(), "tenant_id": self.tenant_id,
            "queue_depth": self.queue_depth, "pending_candidates": len(self.pending_candidates),
            "processed_event_count": len(self.processed_event_ids), "patterns": len(self.patterns),
            "held_effects": list(self.held_effects.values()),
        }


__all__ = ["DreamCycleStats", "DreamEnrichmentWorker"]
