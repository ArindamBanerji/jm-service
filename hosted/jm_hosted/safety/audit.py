"""JM SQLAlchemy adapter for the shared tenant audit chain."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, cast

from dakshineshwari_common import audit as chain
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from jm_hosted.db.models import audit_operations, tenants

GENESIS = chain.GENESIS
OPERATIONS = frozenset({"SPACE_DELETE", "SCORE", "VERIFY", "GATE_HOLD", "CENTROID_UPDATE", "KEY_CREATE", "KEY_REVOKE",
                        "SUBSCRIPTION_ACTIVATED", "SUBSCRIPTION_UPDATED", "SUBSCRIPTION_REACTIVATED", "SUBSCRIPTION_CANCELED", "TIER_CHANGE",
                        "CHARGE_SUBMITTED", "CHARGE_SETTLED", "CANCELLATION_SETTLED", "SPEND_CAP_CHANGE",
                        "OPERATOR_TIER_OVERRIDE"})


class SqlChainStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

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
        rows = (await self.session.execute(select(audit_operations).where(
            audit_operations.c.tenant_id == tenant_id, audit_operations.c.seq >= start_seq)
            .order_by(audit_operations.c.seq))).mappings().all()
        return [_record(cast(Mapping[str, Any], row)) for row in rows]


def _record(row: Mapping[str, Any]) -> chain.AuditRecord:
    return chain.AuditRecord(row["tenant_id"], row["seq"], row["occurred_at"],
                             row["operation"], row["object_id"], row["previous_digest"], row["digest"])


def digest(previous: str, tenant_id: str, operation: str, timestamp: datetime, payload_hash: str) -> str:
    return chain.digest(previous, tenant_id, operation, timestamp, payload_hash,
                        allowed_operations=OPERATIONS)


async def append(session: AsyncSession, tenant_id: str, operation: str,
                 *, object_id: str | None = None, occurred_at: datetime | None = None) -> str:
    return await chain.append(SqlChainStore(session), tenant_id, operation, object_id=object_id,
                              occurred_at=occurred_at, allowed_operations=OPERATIONS)


async def verify(session: AsyncSession, tenant_id: str, *, start_seq: int = 1,
                 previous_digest: str = GENESIS, expected_head: str | None = None) -> bool:
    return await chain.verify(SqlChainStore(session), tenant_id, start_seq=start_seq,
                              previous_digest=previous_digest, expected_head=expected_head,
                              allowed_operations=OPERATIONS)
