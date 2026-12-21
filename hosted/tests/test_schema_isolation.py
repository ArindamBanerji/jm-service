"""The hosted JM schema switch never accepts caller supplied identifiers."""
from __future__ import annotations

from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from jm_hosted.storage import postgres
from jm_hosted.storage.schema import jm_schema, version_table


def test_schema_is_opt_in_and_postgres_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JM_DB_SCHEMA", raising=False)
    assert jm_schema("postgresql") is None
    assert version_table("postgresql") == "alembic_version"
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    assert jm_schema("postgresql") == "jm"
    assert version_table("postgresql") == "jm.jm_alembic_version"
    assert jm_schema("sqlite") is None
    assert version_table("sqlite") == "alembic_version"
    monkeypatch.setenv("JM_DB_SCHEMA", "public;DROP SCHEMA jm")
    with pytest.raises(ValueError, match="JM_DB_SCHEMA"):
        jm_schema("postgresql")


@pytest.mark.asyncio
async def test_store_sets_search_path_on_postgres_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    seen: list[dict] = []

    def make_engine(url: object, **kwargs: object):
        seen.append(kwargs)
        return create_async_engine(cast(Any, url), **kwargs)

    monkeypatch.setattr(postgres, "create_async_engine", make_engine)
    store = postgres.PostgresStore("postgresql://user:password@localhost/jm")
    try:
        assert seen[0]["connect_args"] == {"server_settings": {"search_path": "jm", "lock_timeout": "5s"}}
    finally:
        await store.close()


def test_invalid_schema_rejected_before_store_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JM_DB_SCHEMA", "other")
    with pytest.raises(ValueError, match="JM_DB_SCHEMA"):
        postgres.PostgresStore("postgresql://user:password@localhost/jm")
