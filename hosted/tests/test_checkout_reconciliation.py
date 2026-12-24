"""Drive checkout reservations and callbacks through the owner and webhook routes."""
import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from jm_hosted.db.models import billing_accounts
from jm_hosted.billing.paddle import paddle_error_details
from tests.p3_helpers import tenant
from tests.test_billing import FakePaddle, _activate, _send_event


def test_competing_checkout_and_replay(db_client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    tid, owner = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    entered, release = Event(), Event()
    class SlowGateway(FakePaddle):
        async def create_checkout(self, customer_id, tenant_id, plan, operation_id=None):
            entered.set()
            assert await asyncio.to_thread(release.wait, 10)
            return await super().create_checkout(customer_id, tenant_id, plan, operation_id)
    fake = SlowGateway()
    db_client.app.state.paddle_gateway = fake
    base = f"/v1/tenants/{tid}"
    assert db_client.post(base + "/plan", headers=owner, json={"plan": "pro"}).status_code == 200
    def checkout():
        return db_client.post(base + "/checkout", headers=owner)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(checkout)
        try:
            assert entered.wait(10)
            assert checkout().status_code == 409
        finally:
            release.set()
        result = first.result()
    assert result.status_code == 200 and checkout().json() == result.json()
    assert len(fake.calls) == 2


def test_withdraw_issued_checkout_and_ignore_late_activation(db_client, monkeypatch):
    tid, owner = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    class Gateway(FakePaddle):
        async def cancel_checkout(self, transaction_id):
            self.calls.append(("cancel_checkout", transaction_id))
    fake = Gateway()
    db_client.app.state.paddle_gateway = fake
    base = f"/v1/tenants/{tid}"
    db_client.post(base + "/plan", headers=owner, json={"plan": "pro"}).raise_for_status()
    db_client.post(base + "/checkout", headers=owner).raise_for_status()
    db_client.post(base + "/plan", headers=owner, json={"plan": "free"}).raise_for_status()
    assert fake.calls[-1] == ("cancel_checkout", "txn_checkout")
    assert db_client.post(base + "/checkout", headers=owner).status_code == 409
    data = dict(id="sub_late", customer_id="ctm_fixture", transaction_id="txn_checkout",
                custom_data={"tenant_id": tid}, status="active", items=[{"price_id": "pri_pro"}])
    for kind in ("subscription.created", "subscription.activated"):
        _send_event(db_client, monkeypatch, dict(event_id=str(uuid4()), event_type=kind,
            occurred_at=datetime.now(timezone.utc).isoformat(), data=data)).raise_for_status()
    assert db_client.get("/v1/usage", headers=owner).json()["plan"] == "free"
    store = db_client.app.state.store
    async def account():
        async with store.sessions() as session:
            return (await session.execute(select(billing_accounts).where(
                billing_accounts.c.tenant_id == tid))).mappings().one()
    row = db_client.portal.call(account)
    assert (row["pending_plan"], row["account_status"]) == (None, "active")


def test_signed_cancellation_controls_effective_tier(db_client, monkeypatch):
    tid, owner = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, owner, fake)
    base = f"/v1/tenants/{tid}"
    response = db_client.post(base + "/plan", headers=owner, json={"plan": "free"})
    assert response.status_code == 200 and fake.calls[-1] == ("cancel", "sub_fixture")
    assert db_client.post(base + "/plan", headers=owner, json={"plan": "free"}).json() == response.json()
    assert fake.calls.count(("cancel", "sub_fixture")) == 1
    assert db_client.get("/v1/usage", headers=owner).json()["plan"] == "pro"
    data = dict(id="sub_fixture", customer_id="ctm_fixture", custom_data={"tenant_id": tid})
    _send_event(db_client, monkeypatch, dict(event_id=str(uuid4()), event_type="subscription.canceled",
        occurred_at=datetime.now(timezone.utc).isoformat(), data=data)).raise_for_status()
    assert db_client.get("/v1/usage", headers=owner).json()["plan"] == "free"
    assert db_client.post(base + "/portal", headers=owner).status_code == 409
    assert db_client.post(base + "/plan", headers=owner, json={"plan": "pro"}).status_code == 200


def test_unknown_payment_failure_does_not_suspend_free_account(db_client, monkeypatch):
    tid, owner = tenant(db_client)
    event = dict(event_id=str(uuid4()), event_type="transaction.payment_failed",
                 occurred_at=datetime.now(timezone.utc).isoformat(),
                 data={"id": "txn_unbound", "custom_data": {"tenant_id": tid}})
    _send_event(db_client, monkeypatch, event).raise_for_status()
    async def status():
        async with db_client.app.state.store.sessions() as session:
            return await session.scalar(select(billing_accounts.c.account_status).where(
                billing_accounts.c.tenant_id == tid))
    assert db_client.portal.call(status) == "active"


def test_checkout_diagnostics_do_not_echo_provider_values():
    import json
    from paddle_billing.Exceptions.ApiError import ApiError, FieldError
    from requests import Response
    private = "person@example.test"
    response = Response()
    response.status_code = 422
    response._content = json.dumps({"meta": {"request_id": private}}).encode()
    error = ApiError(response, private, private, private, private, FieldError(private, private))
    assert private not in json.dumps(paddle_error_details(error))


def test_callback_recovers_remote_checkout_after_lost_response(db_client, monkeypatch):
    tid, owner = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    class LostResponse(FakePaddle):
        async def create_checkout(self, customer_id, tenant_id, plan, operation_id=None):
            self.operation_id = operation_id
            raise TimeoutError("lost provider response")
    fake = LostResponse()
    db_client.app.state.paddle_gateway = fake
    base = f"/v1/tenants/{tid}"
    db_client.post(base + "/plan", headers=owner, json={"plan": "pro"}).raise_for_status()
    assert db_client.post(base + "/checkout", headers=owner).status_code == 502
    assert db_client.post(base + "/checkout", headers=owner).status_code == 409
    url = "https://checkout.example.test/recovered"
    event = dict(event_id=str(uuid4()), event_type="transaction.created",
        occurred_at=datetime.now(timezone.utc).isoformat(), data={
            "id": "txn_recovered", "customer_id": "ctm_fixture", "items": [{"price_id": "pri_pro"}],
            "custom_data": {"tenant_id": tid, "checkout_operation_id": fake.operation_id},
            "checkout": {"url": url}})
    _send_event(db_client, monkeypatch, event).raise_for_status()
    assert db_client.post(base + "/checkout", headers=owner).json() == {
        "checkout_url": url, "transaction_id": "txn_recovered"}


def test_payment_failure_before_newer_activation_is_stale(db_client, monkeypatch):
    from datetime import timedelta
    tid, owner = tenant(db_client)
    _activate(db_client, monkeypatch, tid, owner, FakePaddle())
    data = {"id": "txn_old", "subscription_id": "sub_fixture", "customer_id": "ctm_fixture",
            "custom_data": {"tenant_id": tid}}
    _send_event(db_client, monkeypatch, dict(event_id=str(uuid4()), event_type="transaction.payment_failed",
        occurred_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat(), data=data)).raise_for_status()
    async def active():
        async with db_client.app.state.store.sessions() as session:
            return await session.scalar(select(billing_accounts.c.account_status).where(billing_accounts.c.tenant_id == tid))
    assert db_client.portal.call(active) == "active"


def test_subscription_creation_before_checkout_binding(db_client, monkeypatch):
    from sqlalchemy import update
    from jm_hosted.billing.paddle import process_event
    from jm_hosted.db.models import billing_events, checkout_intents, tenants
    tid, owner = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    db_client.app.state.paddle_gateway = FakePaddle()
    base = f"/v1/tenants/{tid}"
    db_client.post(base + "/plan", headers=owner, json={"plan": "pro"}).raise_for_status()
    store = db_client.app.state.store
    async def set_customer():
        async with store.sessions.begin() as session:
            await session.execute(update(tenants).where(tenants.c.id == tid).values(paddle_customer_id="ctm_fixture"))
    db_client.portal.call(set_customer)
    identifier = str(uuid4())
    event = dict(event_type="subscription.created", event_id=identifier,
                 occurred_at=datetime.now(timezone.utc).isoformat(),
                 data={"id": "sub_early", "customer_id": "ctm_fixture", "transaction_id": "txn_checkout",
                       "custom_data": {"tenant_id": tid}, "items": [{"price_id": "pri_pro"}]})
    _send_event(db_client, monkeypatch, event).raise_for_status()
    async def processed():
        async with store.sessions() as session:
            return await session.scalar(select(billing_events.c.processed_at).where(
                billing_events.c.provider_event_id == identifier))
    assert db_client.portal.call(processed) is None
    db_client.post(base + "/checkout", headers=owner).raise_for_status()
    db_client.portal.call(process_event, store, identifier)
    assert db_client.portal.call(processed) is not None
    async def binding():
        async with store.sessions() as session:
            return await session.scalar(select(checkout_intents.c.subscription_id).where(
                checkout_intents.c.tenant_id == tid))
    assert db_client.portal.call(binding) == "sub_early"


def test_plan_change_retires_checkout_superseded_by_operator(db_client, monkeypatch):
    from tests.test_admission_and_usage import set_plan
    tid, owner = tenant(db_client)
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    class Gateway(FakePaddle):
        async def cancel_checkout(self, transaction_id):
            self.calls.append(("retire", transaction_id))
    fake = Gateway()
    db_client.app.state.paddle_gateway = fake
    base = f"/v1/tenants/{tid}"
    db_client.post(base + "/plan", headers=owner, json={"plan": "pro"}).raise_for_status()
    db_client.post(base + "/checkout", headers=owner).raise_for_status()
    set_plan(db_client, tid, "business")
    assert db_client.post(base + "/checkout", headers=owner).status_code == 409
    db_client.post(base + "/plan", headers=owner, json={"plan": "pro"}).raise_for_status()
    assert fake.calls[-1] == ("retire", "txn_checkout")
    assert db_client.get("/v1/usage", headers=owner).json()["plan"] == "business"


def test_unconfirmed_legacy_downgrade_waits_for_provider(db_client, monkeypatch):
    from datetime import timedelta
    from sqlalchemy import update
    tid, owner = tenant(db_client)
    fake = FakePaddle()
    _activate(db_client, monkeypatch, tid, owner, fake)
    store = db_client.app.state.store
    async def legacy_schedule():
        async with store.sessions.begin() as session:
            await session.execute(update(billing_accounts).where(billing_accounts.c.tenant_id == tid)
                .values(pending_plan="free", effective_at=datetime.now(timezone.utc) - timedelta(days=1)))
    db_client.portal.call(legacy_schedule)
    assert db_client.get("/v1/usage", headers=owner).json()["plan"] == "pro"
    response = db_client.post(f"/v1/tenants/{tid}/plan", headers=owner, json={"plan": "free"})
    assert response.status_code == 200 and fake.calls[-1] == ("cancel", "sub_fixture")


@pytest.mark.parametrize("scheduled", [False, True])
def test_retried_provider_cancellation_checks_remote_state(monkeypatch, scheduled):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from jm_hosted.billing.paddle import PaddleGateway, SubscriptionScheduledChangeAction, SubscriptionStatus
    from tests.test_checkout_validation import _validation_error
    gateway = object.__new__(PaddleGateway)
    api = Mock()
    error = _validation_error()
    api.subscriptions.cancel.side_effect = error
    api.subscriptions.get.return_value = SimpleNamespace(status=SubscriptionStatus.Active,
        scheduled_change=SimpleNamespace(action=SubscriptionScheduledChangeAction.Cancel,
            effective_at=datetime.now(timezone.utc)) if scheduled else None)
    monkeypatch.setattr(PaddleGateway, "client", property(lambda self: api))
    if scheduled:
        asyncio.run(gateway.cancel_subscription("sub_test"))
    else:
        with pytest.raises(type(error)):
            asyncio.run(gateway.cancel_subscription("sub_test"))
    api.subscriptions.get.assert_called_once_with("sub_test")
