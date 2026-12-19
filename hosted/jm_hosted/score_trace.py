"""Flushed diagnostic markers for Railway request tracing."""
import json
import os
import sys
from contextlib import contextmanager
from collections.abc import Iterator
from time import perf_counter


def enabled() -> bool:
    return os.getenv("JM_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


def trace(message: str) -> None:
    if enabled():
        print(message, file=sys.stderr, flush=True)


def verify_debug(event: str, **fields: object) -> None:
    """Emit one structured verify diagnostic when JM_VERIFY_DEBUG is enabled."""
    if os.getenv("JM_VERIFY_DEBUG", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return
    payload = {"event": event, **fields}
    print(f"[VERIFY-DEBUG] {json.dumps(payload, default=str, sort_keys=True, separators=(',', ':'))}",
          file=sys.stderr, flush=True)


@contextmanager
def timed(step: str) -> Iterator[None]:
    start = perf_counter()
    trace(f"AUTH before={step}")
    try:
        yield
    finally:
        trace(f"AUTH after={step} elapsed_ms={(perf_counter() - start) * 1000:.2f}")
