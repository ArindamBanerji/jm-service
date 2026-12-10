from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, insert, select

from jm_hosted.billing.paddle import process_event
from jm_hosted.db.models import billing_accounts, billing_events, billing_watermarks, tenants
from tests.p3_helpers import tenant


@pytest.mark.parametrize("history", [0, 512])
@pytest.mark.parametrize("offset,expected", [(-1, "past_due"), (0, "past_due"), (1, "canceled")])
def test_indexed_billing_order(db_client, history, offset, expected):
    store = db_client.app.state.store
    tid, _ = tenant(db_client)
    now = datetime.now(timezone.utc)
    def payload(kind, stamp):
        return dict(event_type=kind, occurred_at=stamp.isoformat(), data=dict(
            id="sub_target", customer_id="customer", custom_data={"tenant_id": tid}))
    async def exercise():
        async with store.sessions.begin() as session:
            await session.execute(tenants.update().where(tenants.c.id == tid).values(paddle_customer_id="customer"))
            await session.execute(billing_accounts.update().where(billing_accounts.c.tenant_id == tid)
                                  .values(paddle_subscription_id="sub_target"))
            if history:
                await session.execute(insert(billing_events), [
                    dict(provider_event_id=str(i), received_at=now, processed_at=now,
                         payload={"event_type": "transaction.completed", "data": {"id": str(i)}})
                    for i in range(history)])
        first, second = str(uuid4()), str(uuid4())
        await store.insert_billing_event(first, payload("subscription.past_due", now))
        await process_event(store, first)
        await store.insert_billing_event(second, payload("subscription.canceled", now + timedelta(seconds=offset)))
        reads = []
        marks = []
        def observe(conn, cursor, sql, params, ctx, many):
            sql = sql.lower()
            if sql.startswith("select") and "from billing_events" in sql:
                reads.append(sql)
            if sql.startswith("insert into billing_watermarks"):
                marks.append(sql)
        event.listen(store.engine.sync_engine, "before_cursor_execute", observe)
        try:
            await process_event(store, second)
        finally:
            event.remove(store.engine.sync_engine, "before_cursor_execute", observe)
        assert len(reads) == 1 and "billing_events.provider_event_id =" in reads[0]
        assert len(marks) == 1 and "on conflict (object_type, object_id)" in marks[0]
        async with store.sessions() as session:
            assert await session.scalar(select(billing_accounts.c.account_status)
                                        .where(billing_accounts.c.tenant_id == tid)) == expected
            assert await session.scalar(select(billing_watermarks.c.event_id)) == (second if offset > 0 else first)
    db_client.portal.call(exercise)


def test_revision_017_preserves_existing_provider_order(migrated_url):
    config = Config("alembic.ini")
    command.downgrade(config, "016_gate_window_index")
    engine = create_engine(migrated_url)
    now = datetime.now(timezone.utc)
    try:
        # Use only columns available at revision 016.
        with engine.begin() as conn:
            for identifier, days in [("first", 0), ("later-id", -1)]:
                conn.execute(billing_events.insert().values(provider_event_id=identifier, received_at=now,
                    processed_at=now, payload=dict(event_type="transaction.completed",
                    occurred_at=(now + timedelta(days=days)).isoformat(),
                    data=dict(id="txn", subscription_id="sub"))))
        command.upgrade(config, "head")
        with engine.begin() as conn:
            rows = conn.execute(select(billing_watermarks)).mappings().all()
            assert {(r["object_type"], r["object_id"], r["event_id"]) for r in rows} == {
                ("transaction", "txn", "first"), ("transaction.subscription", "sub", "first")}
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.execute(billing_events.delete())
            assert not conn.execute(select(billing_watermarks)).all()
    finally:
        engine.dispose()


def test_prebinding_cancellation_fences_older_subscription_event(db_client):
    store = db_client.app.state.store
    tid, _ = tenant(db_client)
    now = datetime.now(timezone.utc)
    async def exercise():
        await store.insert_billing_event("cancel", dict(event_type="subscription.canceled",
            occurred_at=now.isoformat(), data={"id": "sub_unbound"}))
        await process_event(store, "cancel")
        async with store.sessions.begin() as session:
            await session.execute(billing_accounts.update().where(billing_accounts.c.tenant_id == tid)
                                  .values(paddle_subscription_id="sub_unbound"))
        await store.insert_billing_event("older", dict(event_type="subscription.past_due",
            occurred_at=(now - timedelta(minutes=1)).isoformat(), data={"id": "sub_unbound"}))
        await process_event(store, "older")
        async with store.sessions() as session:
            assert await session.scalar(select(billing_accounts.c.account_status)
                                        .where(billing_accounts.c.tenant_id == tid)) == "active"
            assert await session.scalar(select(billing_watermarks.c.event_id)) == "cancel"
    db_client.portal.call(exercise)
