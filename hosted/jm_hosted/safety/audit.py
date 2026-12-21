"""JM SQLAlchemy adapter for the shared tenant audit chain."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, cast

from dakshineshwari_common import audit as chain
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import audit_operations, tenants

GENESIS = chain.GENESIS
OPERATIONS = frozenset({"SPACE_DELETE", "SCORER_CHANGE", "SCORE", "VERIFY", "GATE_HOLD", "CENTROID_UPDATE", "KEY_CREATE", "KEY_REVOKE",
                        "SUBSCRIPTION_ACTIVATED", "SUBSCRIPTION_UPDATED", "SUBSCRIPTION_REACTIVATED", "SUBSCRIPTION_CANCELED", "TIER_CHANGE",
                        "CHARGE_SUBMITTED", "CHARGE_SETTLED", "CANCELLATION_SETTLED", "SPEND_CAP_CHANGE",
                        "OPERATOR_TIER_OVERRIDE", "ENTITY_ERASE", "CONSERVATION_GRANT", "CONSERVATION_POLICY"})


class SqlChainStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.end_seq: int | None = None

    async def lock_tenant(self, tenant_id: str) -> bool:
        row = (await self.session.execute(select(tenants.c.id).where(tenants.c.id == tenant_id)
                                          .with_for_update())).scalar_one_or_none()
        return row is not None

    async def latest(self, tenant_id: str) -> chain.AuditRecord | None:
        row = (await self.session.execute(select(audit_operations).where(audit_operations.c.tenant_id == tenant_id)
                                          .order_by(audit_operations.c.seq.desc()).limit(1))).mappings().first()
        return _record(cast(Mapping[str, Any], row)) if row else None

    async def insert(self, record: chain.AuditRecord) -> None:
        await self.session.execute(insert(audit_operations).values(tenant_id=record.tenant_id,
            seq=record.seq, occurred_at=record.occurred_at, operation=record.operation,
            object_id=record.object_id, previous_digest=record.previous_digest, digest=record.digest))

    async def entries(self, tenant_id: str, start_seq: int) -> Sequence[chain.AuditRecord]:
        """Read one indexed page. The verifier supplies the terminal sequence."""
        query = select(audit_operations).where(audit_operations.c.tenant_id == tenant_id,
                                                audit_operations.c.seq >= start_seq)
        if self.end_seq is not None:
            query = query.where(audit_operations.c.seq <= self.end_seq)
        rows = (await self.session.execute(query.order_by(audit_operations.c.seq)
                                           .limit(256))).mappings()
        return [_record(cast(Mapping[str, Any], row)) for row in rows]


def _record(row: Mapping[str, Any]) -> chain.AuditRecord:
    return chain.AuditRecord(row["tenant_id"], row["seq"], row["occurred_at"],
                             row["operation"], row["object_id"], row["previous_digest"], row["digest"])


def digest(previous: str, tenant_id: str, operation: str, timestamp: datetime, payload_hash: str) -> str:
    return chain.digest(previous, tenant_id, operation, timestamp, payload_hash,
                        allowed_operations=OPERATIONS)


async def append(session: AsyncSession, tenant_id: str, operation: str,
                 *, object_id: str | None = None, occurred_at: datetime | None = None,
                 following: tuple[str, str] | None = None, tenant_locked: bool = False) -> str:
    store = SqlChainStore(session)
    if following is None and not tenant_locked:
        return await chain.append(store, tenant_id, operation, object_id=object_id,
                                  occurred_at=occurred_at, allowed_operations=OPERATIONS)
    if not tenant_locked and not await store.lock_tenant(tenant_id):
        raise LookupError("Tenant not found")
    head = await store.latest(tenant_id)
    previous = head.digest if head else GENESIS
    seq = head.seq if head else 0
    operations: list[tuple[str, str | None]] = [(operation, object_id)]
    if following:
        operations.append(following)
    rows = []
    for name, identifier in operations:
        seq += 1
        stamp = occurred_at or datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        value = digest(previous, tenant_id, name, stamp, chain.metadata_hash(identifier))
        rows.append(dict(tenant_id=tenant_id, seq=seq, occurred_at=stamp, operation=name,
                         object_id=identifier, previous_digest=previous, digest=value))
        previous = value
    await session.execute(insert(audit_operations), rows)
    return previous


async def verify(session: AsyncSession, tenant_id: str, *, start_seq: int = 1,
                 previous_digest: str = GENESIS, expected_head: str | None = None) -> bool:
    if start_seq < 1 or len(previous_digest) != 64:
        return False
    store = SqlChainStore(session)
    terminal = await store.latest(tenant_id)
    if terminal is None or start_seq > terminal.seq:
        return expected_head is None or previous_digest == expected_head
    store.end_seq = terminal.seq
    while start_seq <= terminal.seq:
        records = await store.entries(tenant_id, start_seq)
        if not records:
            return False
        for record in records:
            try:
                value = digest(previous_digest, tenant_id, record.operation, record.occurred_at,
                               chain.metadata_hash(record.object_id))
            except (ValueError, TypeError):
                return False
            if record.seq != start_seq or record.previous_digest != previous_digest or record.digest != value:
                return False
            previous_digest = value
            start_seq += 1
    return previous_digest == terminal.digest and (expected_head is None or previous_digest == expected_head)
