"""Bounded request history used by the tenant-scoped dashboard."""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from threading import RLock
from time import perf_counter
from typing import Any, Awaitable, Callable

from jm_hosted._typing import Request


@dataclass(frozen=True)
class RequestLogEntry:
    """The small, JSON-safe request record exposed to dashboard consumers."""

    timestamp: datetime
    method: str
    path: str
    status: int
    latency_ms: float
    tenant_id: str | None

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["timestamp"] = self.timestamp.isoformat()
        return value


class RequestLogBuffer:
    """Thread-safe ring buffer with a fixed memory bound."""

    def __init__(self, maxlen: int = 500) -> None:
        if maxlen < 1:
            raise ValueError("maxlen must be positive")
        self._entries: deque[RequestLogEntry] = deque(maxlen=maxlen)
        self._lock = RLock()

    def append(self, entry: RequestLogEntry) -> None:
        with self._lock:
            self._entries.append(entry)

    def recent(self, tenant_id: str | None = None) -> list[RequestLogEntry]:
        with self._lock:
            entries = list(reversed(self._entries))
        if tenant_id is None:
            return entries
        return [entry for entry in entries if entry.tenant_id == tenant_id]


def excluded_path(path: str) -> bool:
    """Avoid noisy health probes and dashboard bundle requests."""
    normalized = path.rstrip("/") or "/"
    return normalized in {"/health", "/v1/health", "/jm/health", "/jm/v1/health",
                          "/configuration", "/v1/configuration", "/jm/configuration", "/jm/v1/configuration"} \
        or normalized == "/jm/dashboard" or normalized.startswith("/jm/dashboard/")


async def request_log_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Any]],
) -> Any:
    """Record completed API requests, including authentication failures."""
    if excluded_path(request.url.path):
        return await call_next(request)
    started = perf_counter()
    response: Any = None
    status = 500
    try:
        response = await call_next(request)
        status = int(response.status_code)
        return response
    finally:
        buffer = getattr(request.app.state, "request_log", None)
        if isinstance(buffer, RequestLogBuffer):
            buffer.append(RequestLogEntry(
                timestamp=datetime.now(timezone.utc), method=request.method,  # TIMING-SAFE: server-owned UTC timestamp
                path=request.url.path, status=status,
                latency_ms=round((perf_counter() - started) * 1000, 2),
                tenant_id=getattr(request.state, "tenant_id", None)))


__all__ = ["RequestLogBuffer", "RequestLogEntry", "excluded_path", "request_log_middleware"]
