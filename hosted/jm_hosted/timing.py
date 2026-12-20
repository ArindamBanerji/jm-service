"""Timing utilities — all timestamp comparisons go through here.

RULE: Never compare a client-supplied timestamp against server
datetime.now(). The only valid comparisons are:
  1. Temporal ordering between two timestamps from the SAME source
     (e.g., observed_at >= scored_at — both from client or both from DB)
  2. Coarse bounds against server time with generous tolerance
     (e.g., not more than 24 hours in the future)

See docs/timing_audit_v1.md for the full audit.
"""
from datetime import datetime, timedelta, timezone


def is_not_future(ts: datetime, *, tolerance_hours: int = 24) -> bool:
    """Return whether ``ts`` is within the tolerated future window.

    The generous default absorbs ordinary client/server clock skew. This is
    the only server-now comparison permitted for client-supplied timestamps.
    """
    return ts <= datetime.now(timezone.utc) + timedelta(hours=tolerance_hours)


def is_after(later: datetime, earlier: datetime) -> bool:
    """Return whether two timestamps are in temporal order.

    Both timestamps must come from the same clock/source.
    """
    return later >= earlier


def server_now() -> datetime:
    """Return the current timezone-aware UTC time for logging and metadata."""
    return datetime.now(timezone.utc)
