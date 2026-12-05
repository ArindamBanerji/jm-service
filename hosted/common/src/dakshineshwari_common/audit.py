"""Tenant-scoped SHA-256 chain over product-owned operation metadata."""
from __future__ import annotations

import hashlib
from collections.abc import Container, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

GENESIS = "0" * 64


@dataclass(frozen=True)
class AuditRecord:
    tenant_id: str
    seq: int
    occurred_at: datetime
    operation: str
    object_id: str | None
    previous_digest: str
    digest: str


class ChainStore(Protocol):
    async def lock_tenant(self, tenant_id: str) -> bool: ...
    async def latest(self, tenant_id: str) -> AuditRecord | None: ...
    async def insert(self, record: AuditRecord) -> None: ...
    async def entries(self, tenant_id: str, start_seq: int) -> Sequence[AuditRecord]: ...


def metadata_hash(object_id: str | None) -> str:
    return hashlib.sha256((object_id or "").encode()).hexdigest()


def digest(previous: str, tenant_id: str, operation: str, timestamp: datetime,
           payload_hash: str, *, allowed_operations: Container[str] | None = None) -> str:
    if (not operation or (allowed_operations is not None and operation not in allowed_operations)
            or len(previous) != 64 or len(payload_hash) != 64):
        raise ValueError("Invalid audit metadata")
    utc = timestamp.replace(tzinfo=timezone.utc) if timestamp.tzinfo is None else timestamp.astimezone(timezone.utc)
    fields = (previous, tenant_id, operation, utc.isoformat(), payload_hash)
    return hashlib.sha256("".join(fields).encode()).hexdigest()


async def append(store: ChainStore, tenant_id: str, operation: str, *, object_id: str | None = None,
                 occurred_at: datetime | None = None,
                 allowed_operations: Container[str] | None = None) -> str:
    """Call within the same transaction as the product mutation."""
    if not await store.lock_tenant(tenant_id):
        raise LookupError("Tenant not found")
    latest = await store.latest(tenant_id)
    previous = latest.digest if latest else GENESIS
    seq = latest.seq + 1 if latest else 1
    when = occurred_at or datetime.now(timezone.utc)
    value = digest(previous, tenant_id, operation, when, metadata_hash(object_id),
                   allowed_operations=allowed_operations)
    await store.insert(AuditRecord(tenant_id, seq, when, operation, object_id, previous, value))
    return value


async def verify(store: ChainStore, tenant_id: str, *, start_seq: int = 1,
                 previous_digest: str = GENESIS, expected_head: str | None = None,
                 allowed_operations: Container[str] | None = None) -> bool:
    if start_seq < 1 or len(previous_digest) != 64:
        return False
    previous = previous_digest
    rows = await store.entries(tenant_id, start_seq)
    for expected_seq, row in enumerate(rows, start_seq):
        try:
            actual = digest(previous, tenant_id, row.operation, row.occurred_at,
                            metadata_hash(row.object_id), allowed_operations=allowed_operations)
        except (ValueError, TypeError):
            return False
        if (row.tenant_id != tenant_id or row.seq != expected_seq
                or row.previous_digest != previous or row.digest != actual):
            return False
        previous = row.digest
    return expected_head is None or previous == expected_head
