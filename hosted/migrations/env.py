"""Alembic environment, with a local SQLite default."""
from __future__ import annotations

import os
import asyncio
from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.ext.asyncio import async_engine_from_config
from jm_hosted.db.models import metadata
from jm_hosted.storage.database_url import normalize_database_url
from jm_hosted.storage.schema import jm_schema

config = context.config
if config.config_file_name and config.get_section("loggers"):
    fileConfig(config.config_file_name)
url, connect_args = normalize_database_url(os.environ.get("DATABASE_URL", "sqlite:///./test.db"))
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
target_metadata = metadata

if context.is_offline_mode():
    schema = jm_schema("postgresql" if url.startswith("postgresql") else "sqlite")
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata,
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
                if schema:
                    connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS jm")
                    connection.exec_driver_sql("SET LOCAL search_path TO jm")
                connection.exec_driver_sql("SELECT pg_advisory_xact_lock(" 
                    "hashtextextended(current_database() || ':' || current_schema(), 0))")
                context.configure(connection=connection, target_metadata=target_metadata,
                                  version_table="jm_alembic_version" if schema else "alembic_version",
                                  version_table_schema=schema)
                with context.begin_transaction():
                    context.run_migrations()
        else:
            context.configure(connection=connection, target_metadata=target_metadata)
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
