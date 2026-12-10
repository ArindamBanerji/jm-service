"""PostgreSQL locks and SQL budgets on hosted production transaction paths."""
import asyncio
import threading

import pytest
from sqlalchemy import event

from jm_hosted.safety.audit import verify as verify_chain
from jm_hosted.storage import flows
from jm_hosted.storage.purge import lock_lifecycle
from tests.test_concurrency import pg_schema, flow_keys, _setup, _score, _verification, _verify


@pytest.mark.asyncio
async def test_erasure_waits_before_taking_product_row_locks(pg_schema, flow_keys, monkeypatch):
    store = pg_schema.store()
    entered, release, erase_started = asyncio.Event(), asyncio.Event(), asyncio.Event()
    try:
        tid, (sid,) = await _setup(store)
        receipt = await _score(store, tid, sid)
        payload, request = await _verification(store, tid, sid, receipt.receipt_id)
        append = flows.audit_append
        async def paused(session, tenant_id, operation, **kwargs):
            if operation == "VERIFY":
                entered.set()
                await release.wait()
            return await append(session, tenant_id, operation, **kwargs)
        monkeypatch.setattr(flows, "audit_append", paused)
        async def erasure_admission():
            async with store.sessions.begin() as session:
                erase_started.set()
                await lock_lifecycle(session, tid, erasing=True)
        verification = asyncio.create_task(_verify(store, tid, sid, payload, request))
        await asyncio.wait_for(entered.wait(), 5)
        erasure = asyncio.create_task(erasure_admission())
        await erase_started.wait()
        try:
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(erasure), 0.2)
        finally:
            release.set()
        result, _ = await asyncio.wait_for(asyncio.gather(verification, erasure), 5)
        assert result.verdict == "CONFIRM"
        async with store.sessions() as session:
            assert await verify_chain(session, tid)
    finally:
        release.set()
        await store.close()


@pytest.mark.asyncio
async def test_scoring_cpu_and_fenced_usage_write(pg_schema, flow_keys, monkeypatch):
    store = pg_schema.store()
    try:
        tid, (sid,) = await _setup(store, paid=True)
        loop_thread = threading.get_ident()
        calls, writes = [], []
        original = flows.build_scorer
        def build(config):
            calls.append(threading.get_ident())
            return original(config)
        def observe(conn, cursor, sql, params, ctx, many):
            if sql.startswith(("INSERT INTO monthly_usage", "UPDATE monthly_usage")):
                writes.append(sql)
        monkeypatch.setattr(flows, "build_scorer", build)
        event.listen(store.engine.sync_engine, "before_cursor_execute", observe)
        try:
            scored = await _score(store, tid, sid)
        finally:
            event.remove(store.engine.sync_engine, "before_cursor_execute", observe)
        assert len(calls) == len(writes) == 1 and calls[0] != loop_thread
        assert "ON CONFLICT" in writes[0] and scored.revision == 0
        async with store.sessions() as session:
            assert await verify_chain(session, tid)
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_registration_window_shared_across_restarts(pg_schema):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4
    peer = uuid4().hex
    now = datetime.now(timezone.utc)
    first, second = pg_schema.store(), pg_schema.store()
    try:
        admitted = await asyncio.gather(*(store.registration_retry_after(peer, now)
            for store in [first, second] * 3))
        assert sorted(admitted) == [0, 0, 0, 0, 0, 3600]
        await first.close()
        first = pg_schema.store()
        assert await first.registration_retry_after(peer, now + timedelta(seconds=3500)) == 100
        assert await second.registration_retry_after(peer, now + timedelta(hours=1)) == 0
    finally:
        await first.close()
        await second.close()


@pytest.mark.asyncio
async def test_revocation_respects_tenant_fence(pg_schema):
    from datetime import datetime, timezone
    from uuid import uuid4
    from sqlalchemy import select
    from jm_hosted.db.models import api_keys, tenants
    from jm_hosted.storage.postgres import InactiveKey
    store = pg_schema.store()
    try:
        tid = await store.provision_tenant(str(uuid4()) + "@example.test", False, str(uuid4()))
        key = await store.create_key(tid, str(uuid4()), "scorer")
        async with store.sessions.begin() as recovery:
            await recovery.execute(select(tenants.c.id).where(tenants.c.id == tid).with_for_update())
            revoke = asyncio.create_task(store.revoke_key(tid, key))
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.shield(revoke), 0.2)
            # Recovery must still be able to reserve the key while it owns the tenant.
            await recovery.execute(select(api_keys.c.id).where(api_keys.c.id == key).with_for_update(nowait=True))
        assert await asyncio.wait_for(revoke, 5)
        with pytest.raises(InactiveKey):
            await store.rate_limit(key, 60, datetime.now(timezone.utc))
        async with store.sessions() as session:
            assert await verify_chain(session, tid)
    finally:
        await store.close()
