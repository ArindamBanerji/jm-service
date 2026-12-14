"""Provider-neutral connector contract.

Connectors exchange plain dictionaries so the boundary remains independent of
the provider SDK and can be persisted in ``connector_events`` without custom
serialization.  Implementations should keep provider-specific fields under
``properties`` or ``raw``.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, TypeAlias

RawEvent: TypeAlias = dict[str, Any]
NormalizedEvent: TypeAlias = dict[str, Any]


class ConnectorBase(ABC):
    """Minimal polling, normalization and health interface for a connector."""

    provider: str = "unknown"

    @abstractmethod
    def poll(self, *, cursor: str | None = None, limit: int = 100) -> list[RawEvent]:
        """Return at most ``limit`` raw provider events after ``cursor``."""

    @abstractmethod
    def normalize(self, raw_event: Mapping[str, Any]) -> NormalizedEvent:
        """Map one provider event to the JM entity/timeline contract."""

    @abstractmethod
    def health(self) -> dict[str, Any]:
        """Return status, last poll timestamp and error/rate-limit counters."""

    @staticmethod
    def isoformat(value: datetime | None) -> str | None:
        """Serialize connector timestamps consistently at the boundary."""
        return value.isoformat() if value is not None else None

    @staticmethod
    def bounded_batch(events: Sequence[RawEvent], limit: int) -> list[RawEvent]:
        if limit < 1:
            return []
        return list(events[:limit])
