"""Alembic environment, with a local SQLite default."""
from __future__ import annotations

import os
import asyncio
from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.ext.asyncio import async_engine_from_config
from jm_hosted.db.models import billing_watermarks, log_metadata, metadata, public_metadata
from jm_hosted.storage.database_url import normalize_database_url
from jm_hosted.storage.schema import jm_schema

config = context.config
if config.config_file_name and config.get_section("loggers"):
    fileConfig(config.config_file_name)
url, connect_args = normalize_database_url(os.environ.get("DATABASE_URL", "sqlite:///./test.db"))
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
target_metadata = [metadata, log_metadata, public_metadata, billing_watermarks.metadata]
owned_tables = {name for collection in target_metadata for name in collection.tables}


def include_name(name, type_, parent_names):
    return type_ != "table" or name in owned_tables

if context.is_offline_mode():
    schema = jm_schema("postgresql" if url.startswith("postgresql") else "sqlite")
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata, include_name=include_name,
                      literal_binds=True, version_table="jm_alembic_version" if schema else "alembic_version",
                      version_table_schema=schema)
    with context.begin_transaction():
        context.run_migrations()
else:
    def migrate(connection):
        if connection.dialect.name == "postgresql":
            # Lock before Alembic reads its current revision. A second replica
            # waits, then sees the revision committed by the first replica.
            with connection.begin():
                schema = jm_schema(connection.dialect.name)
                namespace = "'jm'" if schema else "current_schema()"
                connection.exec_driver_sql("SELECT pg_advisory_xact_lock("
                    f"hashtextextended(current_database() || ':' || {namespace}, 0))")
                if schema:
                    connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS jm")
                    connection.exec_driver_sql("SET LOCAL search_path TO jm")
                context.configure(connection=connection, target_metadata=target_metadata, include_name=include_name,
                                  version_table="jm_alembic_version" if schema else "alembic_version",
                                  version_table_schema=schema)
                with context.begin_transaction():
                    context.run_migrations()
        else:
            context.configure(connection=connection, target_metadata=target_metadata, include_name=include_name)
            with context.begin_transaction():
                context.run_migrations()

    if "+asyncpg" in url:
        async def run_async() -> None:
            engine = async_engine_from_config(config.get_section(config.config_ini_section, {}),
                                              prefix="sqlalchemy.", poolclass=pool.NullPool,
                                              connect_args=connect_args)
            async with engine.connect() as connection:
                await connection.run_sync(migrate)
            await engine.dispose()
        asyncio.run(run_async())
    else:
        engine = engine_from_config(config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.", poolclass=pool.NullPool)
        with engine.connect() as connection:
            migrate(connection)
