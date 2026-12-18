"""Normalize asyncpg URLs using DLJ's Railway SSL policy."""
from __future__ import annotations

import os
from jm_hosted.score_trace import enabled, trace
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def normalize_database_url(url: str) -> tuple[str, dict[str, bool]]:
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+asyncpg://", 1)
    if not url.startswith("postgresql+asyncpg://"):
        return url, {}
    parsed = urlsplit(url)
    options = parse_qsl(parsed.query, keep_blank_values=True)
    ssl_modes = [value for key, value in options if key == "sslmode"]
    clean_query = urlencode([(key, value) for key, value in options if key != "sslmode"])
    clean_url = urlunsplit(parsed._replace(query=clean_query))
    if ssl_modes:
        if ssl_modes[-1] not in {"require", "disable"}:
            raise ValueError("Unsupported database SSL mode")
        return clean_url, {"ssl": ssl_modes[-1] == "require"}
    # Railway private-network hosts do not require SSL.
    hostname = parsed.hostname or ""
    if hostname.endswith(".railway.internal"):
        return clean_url, {"ssl": False}
    if os.getenv("RAILWAY_ENVIRONMENT"):
        return clean_url, {"ssl": True}
    return clean_url, {}


_reported_roles: set[str] = set()


def pool_options(role: str) -> dict[str, int]:
    """Return a bounded per-process PostgreSQL connection budget."""
    prefix = f"JM_{role.upper()}_POOL_"
    default_size = os.environ.get("DATABASE_POOL_SIZE", "20") if role == "api" else "4" if role == "worker" else "2"
    size = int(os.environ.get(prefix + "SIZE", default_size))
    overflow = int(os.environ.get(prefix + "OVERFLOW", "5" if role == "api" else "0"))
    timeout = int(os.environ.get(prefix + "TIMEOUT", "10"))
    if size < 1 or overflow < 0 or timeout < 1:
        raise ValueError(f"Invalid {prefix}SIZE, OVERFLOW or TIMEOUT (API size defaults to DATABASE_POOL_SIZE)")
    options = {"pool_size": size, "max_overflow": overflow, "pool_timeout": timeout}
    if enabled() and role not in _reported_roles:
        trace(f"POOL_OPTIONS role={role} {options}")
        _reported_roles.add(role)
    return options
