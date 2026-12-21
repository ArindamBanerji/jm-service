"""Normalize offset-aware instants and apply the verify admission windows.

Observations and receipts can originate on different clocks. Allow a bounded
skew at issuance and a coarse future sanity window at receipt.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import AwareDatetime, TypeAdapter

_wire_time: TypeAdapter[datetime] = TypeAdapter(AwareDatetime)


def normalize_timestamp(value: datetime | str | int | float) -> datetime:
    """Canonicalize a supported wire instant, preserving the absolute time."""
    parsed = value if isinstance(value, datetime) else _wire_time.validate_python(value)
    if parsed.utcoffset() is None:
        raise ValueError("A timezone is required")
    try:
        return parsed.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("Timestamp outside UTC range") from None


def parse_timestamp(value: str, *, assume_utc: bool = False, zone_name: str | None = None) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None and zone_name is not None:
        try:
            zone = ZoneInfo(zone_name)
        except (ZoneInfoNotFoundError, TypeError):
            raise ValueError("Unknown timestamp timezone") from None
        local = parsed.replace(tzinfo=zone)
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            raise ValueError("A numeric offset is required at a timezone transition")
        return normalize_timestamp(local)
    if assume_utc and parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return normalize_timestamp(parsed)


def unix_seconds(value: float) -> datetime:
    """Decode provider epoch seconds without consulting platform-local time."""
    try:
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=value)
    except (ValueError, OverflowError):
        raise ValueError("Invalid Unix timestamp") from None


def precedes_receipt(observed: datetime, issued: datetime) -> bool:
    """Allow five seconds of cross-host skew at the receipt boundary."""
    return issued - observed > timedelta(seconds=5)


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
