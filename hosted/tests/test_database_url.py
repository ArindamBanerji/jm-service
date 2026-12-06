"""Railway URL normalization shared by Alembic and hosted storage."""
from __future__ import annotations

import pytest
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from jm_hosted.storage.database_url import normalize_database_url


def test_sslmode_require_is_removed_and_passed_to_asyncpg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
    url, connect_args = normalize_database_url(
        "postgresql://user:secret@db.example.test/jm?application_name=jm&sslmode=require")
    assert url == "postgresql+asyncpg://user:secret@db.example.test/jm?application_name=jm"
    assert connect_args == {"ssl": True}


def test_postgres_alias_and_sslmode_disable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
    url, connect_args = normalize_database_url("postgres://user:secret@db.example.test/jm?sslmode=disable")
    assert url == "postgresql+asyncpg://user:secret@db.example.test/jm"
    assert connect_args == {"ssl": False}


def test_unsupported_sslmode_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported database SSL mode"):
        normalize_database_url("postgresql://user:secret@db.example.test/jm?sslmode=verify-full")


def test_railway_private_host_disables_ssl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    url, connect_args = normalize_database_url("postgresql://user:secret@postgres.railway.internal/jm")
    assert url == "postgresql+asyncpg://user:secret@postgres.railway.internal/jm"
    assert connect_args == {"ssl": False}


def test_railway_external_host_requires_ssl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    url, connect_args = normalize_database_url("postgresql+asyncpg://user:secret@public.example.test/jm")
    assert url == "postgresql+asyncpg://user:secret@public.example.test/jm"
    assert connect_args == {"ssl": True}


def test_sqlite_url_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    assert normalize_database_url("sqlite:///./test.db") == ("sqlite:///./test.db", {})


def test_alembic_upgrades_with_sslmode_query(
    recovery_postgres_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The actual asyncpg migration connection must not receive sslmode."""
    base = make_url(recovery_postgres_url)
    database = "jm_sslmode_" + uuid4().hex
    maintenance = create_engine(base.set(drivername="postgresql+psycopg2", database="postgres"),
                                isolation_level="AUTOCOMMIT")
    try:
        with maintenance.connect() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {database}")
        monkeypatch.delenv("JM_DB_SCHEMA", raising=False)
        monkeypatch.setenv("DATABASE_URL", base.set(drivername="postgresql", database=database)
                              .update_query_dict({"sslmode": "disable"})
                              .render_as_string(hide_password=False))
        configuration = Config("alembic.ini")
        command.upgrade(configuration, "head")
        check = create_engine(base.set(drivername="postgresql+psycopg2", database=database))
        try:
            with check.connect() as connection:
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                    ScriptDirectory.from_config(configuration).get_current_head())
        finally:
            check.dispose()
    finally:
        with maintenance.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE IF EXISTS {database} WITH (FORCE)")
        maintenance.dispose()
