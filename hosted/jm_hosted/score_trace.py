"""Flushed diagnostic markers for Railway request tracing."""
import logging
import os
import sys
from contextlib import contextmanager
from collections.abc import Iterator
from time import perf_counter
from threading import Lock

class LogBudget(logging.Filter):
    """Bound emitted records per process without waiting in request handlers."""

    def __init__(self, per_second: int):
        super().__init__()
        self.limit = per_second
        self.lock = Lock()
        self.second = -1
        self.used = 0

    def admit(self) -> bool:
        with self.lock:
            second = int(perf_counter())
            if self.second != second:
                self.second, self.used = second, 0
            if self.used >= self.limit:
                return False
            self.used += 1
            return True

    def filter(self, record: logging.LogRecord) -> bool:
        return self.admit()


_debug_budget = LogBudget(20)


def enabled() -> bool:
    return os.getenv("JM_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


def trace(message: str) -> None:
    if enabled() and _debug_budget.admit():
        print(message, file=sys.stderr, flush=True)


@contextmanager
def timed(step: str) -> Iterator[None]:
    start = perf_counter()
    trace(f"AUTH before={step}")
    try:
        yield
    finally:
        trace(f"AUTH after={step} elapsed_ms={(perf_counter() - start) * 1000:.2f}")
