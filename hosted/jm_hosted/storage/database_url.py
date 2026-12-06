"""Normalize asyncpg URLs using DLJ's Railway SSL policy."""
from __future__ import annotations

import os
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
