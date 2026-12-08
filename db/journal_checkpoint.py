"""An independently retained SQLite checkpoint for each append-only DLJ journal."""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

Journal = Literal["tenant_erasures", "withdrawals"]


def marker(path: Path) -> Path:
    directory = os.environ.get("DLJ_JOURNAL_CHECKPOINT_DIR")
    if directory:
        root = Path(directory)
        if not root.is_absolute():
            raise ValueError("DLJ_JOURNAL_CHECKPOINT_DIR must be absolute")
    elif any(os.getenv(name, "").strip().lower() == "production" for name in
             ("ENVIRONMENT", "RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME")):
        raise RuntimeError("Configure independently retained DLJ_JOURNAL_CHECKPOINT_DIR")
    else:
        root = path.parent
    name = hashlib.sha256(str(path.resolve()).encode()).hexdigest()
    return root / (name + ".checkpoint.sqlite")


def _connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=10)
    try:
        if not marker(path).is_file():
            raise sqlite3.OperationalError("Journal schema is invalid or provisioning checkpoint is missing")
        db.execute("ATTACH DATABASE ? AS witness", (marker(path).resolve().as_uri() + "?mode=rw",))
        # Both files participate in SQLite's atomic multi-database rollback journal.
        for schema in ("main", "witness"):
            if db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] not in ("delete", "truncate", "persist"):
                raise sqlite3.OperationalError("Journal requires a durable rollback journal mode")
            db.execute(f"PRAGMA {schema}.synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        return db
    except BaseException:
        db.close()
        raise


def provision(path: Path, table: Journal, ddl: str, digest: str | None = None) -> None:
    """Explicit installation, or enrollment of a quiesced journal from a trusted digest."""
    checkpoint = marker(path)
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    if checkpoint.exists():
        raise FileExistsError("Journal is already provisioned")
    if digest is None:
        with path.open("xb"):
            pass
    else:
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError("Journal digest mismatch")
    with checkpoint.open("xb"):
        pass
    with closing(_connect(path)) as db, db:
        if digest is None:
            db.execute(ddl)
        identity = secrets.randbelow(2**31 - 1) + 1
        db.execute(f"PRAGMA main.application_id={identity}")
        db.execute("CREATE TABLE witness.checkpoint(identity INTEGER NOT NULL, high INTEGER NOT NULL)")
        db.execute(f"INSERT INTO witness.checkpoint SELECT ?, coalesce(max(rowid),0) FROM {table}", (identity,))


def open_verified(path: Path, table: Journal) -> sqlite3.Connection:
    db = _connect(path)
    try:
        expected = db.execute("SELECT identity, high FROM witness.checkpoint").fetchall()
        identity = db.execute("PRAGMA main.application_id").fetchone()[0]
        high = db.execute(f"SELECT coalesce(max(rowid),0) FROM {table}").fetchone()[0]
        if expected != [(identity, high)]:
            raise sqlite3.OperationalError("Journal identity or high-water mark mismatch")
        return db
    except BaseException:
        db.close()
        raise


def advance(db: sqlite3.Connection, table: Journal) -> None:
    db.execute(f"UPDATE witness.checkpoint SET high=(SELECT coalesce(max(rowid),0) FROM {table})")
