from __future__ import annotations

import asyncio
import hashlib

from sqlalchemy import select, update

from jm_hosted.db.models import audit_operations
from jm_hosted.safety.audit import append, digest, verify
from jm_hosted.storage.postgres import PostgresStore


def test_digest_deterministic() -> None:
    from datetime import datetime, timezone
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert digest("0" * 64, "tenant", "SCORE", when, "a" * 64) == digest("0" * 64, "tenant", "SCORE", when, "a" * 64)


def test_digest_changes_with_operation() -> None:
    from datetime import datetime, timezone
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert digest("0" * 64, "tenant", "SCORE", when, "a" * 64) != digest("0" * 64, "tenant", "VERIFY", when, "a" * 64)


def test_append_verify_and_tamper(migrated_url: str) -> None:
    async def run() -> None:
        store = PostgresStore(migrated_url)
        tenant = await store.create_tenant("audit@example.test", False)
        async with store.sessions.begin() as session:
            head1 = await append(session, tenant, "KEY_CREATE")
            head2 = await append(session, tenant, "SCORE")
            assert head1 != head2
        async with store.sessions() as session:
            assert await verify(session, tenant, expected_head=head2)
            assert not await verify(session, tenant, expected_head=head1)
            assert await verify(session, tenant, start_seq=2, previous_digest=head1, expected_head=head2)
        async with store.sessions.begin() as session:
            await session.execute(update(audit_operations).where(audit_operations.c.tenant_id == tenant,
                                                               audit_operations.c.seq == 1).values(operation="VERIFY"))
        async with store.sessions() as session:
            assert not await verify(session, tenant)
        await store.close()
    asyncio.run(run())


def test_audit_rollback(migrated_url: str) -> None:
    async def run() -> None:
        store = PostgresStore(migrated_url)
        tenant = await store.create_tenant("rollback@example.test", False)
        try:
            async with store.sessions.begin() as session:
                await append(session, tenant, "SCORE")
                raise RuntimeError("rollback")
        except RuntimeError:
            pass
        async with store.sessions() as session:
            rows = (await session.execute(select(audit_operations).where(audit_operations.c.tenant_id == tenant))).all()
            assert rows == []
        await store.close()
    asyncio.run(run())
