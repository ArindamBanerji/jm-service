"""Fixed, opt-in PostgreSQL schema for hosted JM tables."""
from __future__ import annotations

import os


def jm_schema(dialect: str) -> str | None:
    value = os.environ.get("JM_DB_SCHEMA")
    if value is None or value == "":
        return None
    if value != "jm":
        raise ValueError("JM_DB_SCHEMA must be jm when set")
    return "jm" if dialect == "postgresql" else None


def version_table(dialect: str) -> str:
    return "jm.jm_alembic_version" if jm_schema(dialect) else "alembic_version"
