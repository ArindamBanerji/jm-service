"""Async database engine and request-scoped sessions."""
from __future__ import annotations

import os
import re
import logging
from collections.abc import AsyncIterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import event
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm.exc import StaleDataError
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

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
    # Railway private network: no SSL needed (self-signed cert, traffic already isolated)
    hostname = parsed.hostname or ""
    if hostname.endswith(".railway.internal"):
        return clean_url, {"ssl": False}
    if os.getenv("RAILWAY_ENVIRONMENT"):
        return clean_url, {"ssl": True}
    return clean_url, {}


def sanitize_url(url: str) -> str:
    """Hide URL userinfo and credential-like query parameters in diagnostics."""
    parsed = urlsplit(url)
    netloc = parsed.netloc
    if "@" in netloc:
        userinfo, host = netloc.rsplit("@", 1)
        if ":" in userinfo:
            netloc = f"{userinfo.split(':', 1)[0]}:***@{host}"
    query = urlencode([(key, "***" if key.lower() in {"password", "token", "api_key"} else value)
                       for key, value in parse_qsl(parsed.query, keep_blank_values=True)])
    return urlunsplit(parsed._replace(netloc=netloc, query=query))


def sanitize_database_error(exc: Exception) -> str:
    """Return only approved diagnostic fields, never statement values or driver detail."""
    try:
        parts = [type(exc).__name__]
        statement = getattr(exc, "statement", None)
        if isinstance(statement, str):
            operation = re.match(r"\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM|SELECT\s+FROM|ALTER\s+TABLE)\s+([A-Za-z_][\w.]*)", statement, re.I)
            if operation:
                parts.append(f"{operation.group(1).upper()} {operation.group(2)}")
        source = getattr(exc, "orig", exc)
        state = getattr(source, "sqlstate", None) or getattr(source, "pgcode", None)
        if isinstance(state, str) and re.fullmatch(r"[A-Z0-9]{5}", state, re.I):
            parts.append(f"SQLSTATE {state}")
        return "; ".join(parts)
    except Exception:
        return "Database operation failed (diagnostics withheld)"


async def _rollback(session: AsyncSession) -> None:
    try:
        await session.rollback()
    except Exception as exc:
        logging.getLogger(__name__).error("Database rollback failed: %s", sanitize_database_error(exc))


def batch_storage_error(error: SQLAlchemyError, index: int) -> HTTPException:
    conflict = isinstance(error, (IntegrityError, StaleDataError))
    detail = f"Duplicate or conflict at item {index}" if conflict else "Storage temporarily unavailable"
    return HTTPException(409 if conflict else 503, {"item_index": index, "error": detail})


async def commit_write(session: AsyncSession, *, batch_index: int | None = None) -> None:
    """Make a database write durable before an HTTP success is returned."""
    try:
        if "score_fence" in session.info:
            from trial_guard import finish_scoring
            # In particular, do not flush a new receipt (actor-key FK) while
            # an eraser holds that key and is waiting for our project lock.
            with session.no_autoflush:
                await finish_scoring(session)
        await session.commit()
    except HTTPException:
        await _rollback(session)
        raise
    except Exception as exc:
        await _rollback(session)
        if batch_index is not None and isinstance(exc, SQLAlchemyError):
            raise batch_storage_error(exc, batch_index) from None
        raise HTTPException(500, detail=f"Database commit failed: {sanitize_database_error(exc)}") from None


try:
    DATABASE_URL, CONNECT_ARGS = normalize_database_url(
        os.getenv("DATABASE_URL", "postgresql+asyncpg://localhost/jm_labeling"))
except Exception:
    raise RuntimeError("Database URL is invalid (details withheld)") from None
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
logging.getLogger("aiosqlite").setLevel(logging.WARNING)
logging.getLogger("asyncpg").setLevel(logging.WARNING)
pool_options: dict[str, int] = {}
if DATABASE_URL.startswith("postgresql"):
    try:
        pool_size = int(os.getenv("DLJ_DB_POOL_SIZE", "5"))
        if pool_size < 1:
            raise ValueError
    except ValueError:
        raise RuntimeError("DLJ_DB_POOL_SIZE must be a positive integer") from None
    pool_options = {"pool_size": pool_size, "max_overflow": 10}
try:
    engine = create_async_engine(DATABASE_URL, connect_args=CONNECT_ARGS,
                                 echo=False, hide_parameters=True,
                                 **pool_options)
except Exception as exc:
    raise RuntimeError(f"Database engine setup failed: {sanitize_database_error(exc)}") from None


def enable_sqlite_foreign_keys(db_engine: AsyncEngine) -> None:
    if db_engine.dialect.name == "sqlite":
        @event.listens_for(db_engine.sync_engine, "connect")
        def set_foreign_keys(dbapi_connection, connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()


enable_sqlite_foreign_keys(engine)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except SQLAlchemyError as exc:
            await _rollback(session)
            raise RuntimeError(f"Database operation failed: {sanitize_database_error(exc)}") from None
        except BaseException:
            await _rollback(session)
            raise
