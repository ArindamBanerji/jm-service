"""Owner-visible account history and locally enforced subscription boundaries."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from jm_hosted.db.models import billing_accounts, tenants
from tests.p3_helpers import score, space, tenant


@pytest.fixture
def subscription(db_client, monkeypatch):
    tid, owner = tenant(db_client)
    assert db_client.post("/v1/admin/set-tier", headers={"Authorization": "Bearer test-operator"},
                          json={"tenant_id": tid, "plan": "pro"}).is_success
    async def link():
        async with db_client.app.state.store.sessions.begin() as s:
            await s.execute(update(tenants).filter_by(id=tid).values(paddle_customer_id="ctm_test"))
            await s.execute(update(billing_accounts).filter_by(tenant_id=tid).values(paddle_subscription_id="sub_test"))
    db_client.portal.call(link)
    provider = AsyncMock()
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=12)
    provider.subscription_summary.return_value = (now-timedelta(days=18), end, end, 19.)
    provider.cancel_subscription.return_value = end
    provider.invoices.return_value = []
    monkeypatch.setattr(db_client.app.state, "paddle_gateway", provider, raising=False)
    return tid, owner, provider, end


def test_actual_usage_and_unconfigured_provider(db_client, monkeypatch):
    monkeypatch.delenv("PADDLE_API_KEY", raising=False)
    _, owner = tenant(db_client)
    sid = space(db_client, owner)
    score(db_client, owner, sid)
    info = db_client.get("/v1/account/billing", headers=owner).json()
    assert info["current_plan"] == "free" and info["monthly_price"] == 0
    assert info["usage_this_period"] == {"decisions": 1, "spaces": 1, "entities": 0}
    assert info["limits"]["decisions"] == 10000 and info["limits"]["spaces"] == 1
    assert not info["invoices"] and info["message"] == "Billing history unavailable"


def test_billing_reads_bound_customer_and_subscription(db_client, subscription):
    _, owner, provider, _ = subscription
    data = db_client.get("/v1/account/billing", headers=owner).json()
    assert data["current_plan"] == "pro" and data["monthly_price"] == 19
    assert data["billing_period_end"] == data["next_billing_date"]
    customer, subs, _, cutoff = provider.invoices.await_args.args
    assert customer == "ctm_test" and subs == {"sub_test"}
    assert 364 < (datetime.now(timezone.utc)-cutoff).total_seconds()/86400 < 367


def test_other_tenant_cannot_read_invoices(db_client, subscription):
    _, owner = tenant(db_client)
    assert db_client.get("/v1/account/billing", headers=owner).json()["invoices"] == []
    subscription[2].invoices.assert_not_called()


def test_provider_outage_preserves_local_account(db_client, subscription):
    _, owner, provider, _ = subscription
    provider.invoices.side_effect = OSError()
    info = db_client.get("/v1/account/billing", headers=owner).json()
    assert info["current_plan"] == "pro" and info["message"] == "Billing history unavailable"


@pytest.mark.parametrize("role", ["scorer", "verifier"])
def test_financial_routes_owner_only(db_client, role):
    tid, owner = tenant(db_client)
    created = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role":role})
    headers = {"Authorization": "Bearer " + created.json()["api_key"]}
    assert db_client.get("/v1/account/billing", headers=headers).status_code == 403
    assert db_client.post("/v1/account/cancel", headers=headers).status_code == 403


def test_free_cancel_is_conflict(db_client):
    _, owner = tenant(db_client)
    assert db_client.post("/v1/account/cancel", headers=owner).status_code == 409


def test_checkout_supplies_bound_transaction_for_overlay(db_client, monkeypatch):
    from tests.test_billing import FakePaddle

    _, owner = tenant(db_client)
    monkeypatch.setenv("PADDLE_STARTER_PRICE_ID", "pri_starter")
    monkeypatch.setenv("PADDLE_CLIENT_SIDE_TOKEN", "test_browser")
    monkeypatch.setattr(db_client.app.state, "paddle_gateway", FakePaddle(), raising=False)
    response = db_client.post("/v1/billing/checkout", headers=owner, json={"tier": "starter"})
    assert response.status_code == 200
    assert response.json()["transaction_id"] == "txn_checkout"
    assert response.json()["client_side_token"] == "test_browser"


def test_cancel_is_idempotent_and_keeps_paid_access(db_client, subscription):
    _, owner, provider, end = subscription
    for _ in range(2):
        response = db_client.post("/v1/account/cancel", headers=owner)
        assert response.status_code == 200
        assert response.json()["effective_until"].startswith(end.isoformat()[:19])
    provider.cancel_subscription.assert_awaited_once_with("sub_test")
    data = db_client.get("/v1/account/billing", headers=owner).json()
    assert data["effective_until"] and data["current_plan"] == "pro" and data["next_billing_date"] is None


def test_end_of_access_before_delayed_webhook(db_client, subscription):
    _, owner, provider, _ = subscription
    # Simulate the provider confirming an already effective boundary.
    provider.cancel_subscription.return_value = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert db_client.post("/v1/account/cancel", headers=owner).status_code == 200
    response = db_client.get("/v1/usage", headers=owner)
    assert response.json()["plan"] == "free" and response.headers["X-RateLimit-Limit"] == "10"


def test_cancel_failure_does_not_schedule_downgrade(db_client, subscription):
    _, owner, provider, _ = subscription
    provider.cancel_subscription.side_effect = OSError()
    assert db_client.post("/v1/account/cancel", headers=owner).status_code == 502
    info = db_client.get("/v1/account/billing", headers=owner).json()
    assert info["current_plan"] == "pro" and info["effective_until"] is None


@pytest.mark.parametrize("combined", [True, False])
def test_billing_route_mounts(db_client, combined, monkeypatch):
    _, owner = tenant(db_client)
    if combined:
        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
        monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
        import combined_app
        monkeypatch.setattr(combined_app.app, "state", db_client.app.state)
        api, prefix = TestClient(combined_app.app), "/jm/v1/account"
    else:
        api, prefix = db_client, "/v1/account"
    try:
        assert api.get(prefix+"/billing", headers=owner).status_code == 200
        assert api.post(prefix+"/cancel", headers=owner).status_code == 409
        assert api.get(prefix+"/billing").status_code == 401
    finally:
        if combined:
            api.close()


@pytest.mark.asyncio
async def test_gateway_filters_mixed_customer_history_and_old_invoices(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from jm_hosted.billing.paddle import PaddleGateway, TransactionStatus

    since = datetime.now(timezone.utc) - timedelta(days=365)
    api = Mock()
    def invoice(ident, customer, sub, days):
        return SimpleNamespace(id=ident, customer_id=customer, subscription_id=sub,
            invoice_number="invoice", billed_at=since+timedelta(days=days), status=TransactionStatus.Completed,
            details=SimpleNamespace(totals=SimpleNamespace(total="14900")), currency_code=SimpleNamespace(value="USD"))
    api.transactions.list.return_value = [invoice("current", "mine", "sub", 5),
        invoice("first", "mine", None, 4), invoice("other", "foreign", "sub", 9),
        invoice("unrelated", "mine", "other-product", 8), invoice("old", "mine", "sub", -1)]
    api.transactions.get_invoice_pdf.return_value.url = "https://example.test/invoice"
    monkeypatch.setattr(PaddleGateway, "client", property(lambda self: api))
    rows = await object.__new__(PaddleGateway).invoices("mine", {"sub"}, {"first"}, since)
    assert [i["date"] for i in rows] == [since+timedelta(days=5), since+timedelta(days=4)]
    assert all(i["amount"] == 14900 and i["currency"] == "USD" and i["paddle_invoice_url"] for i in rows)
    assert api.transactions.list.call_args.args[0].customer_ids == ["mine"]
    assert api.transactions.get_invoice_pdf.call_count == 2


def test_paid_usage_matches_provider_period(db_client, subscription):
    _, headers, provider, _ = subscription
    score(db_client, headers, space(db_client, headers))
    assert db_client.get("/v1/account/billing", headers=headers).json()["usage_this_period"]["decisions"] == 1
    end = datetime.now(timezone.utc) - timedelta(days=1)
    provider.subscription_summary.return_value = (end-timedelta(days=30), end, end, 29.)
    report = db_client.get("/v1/account/billing", headers=headers).json()
    assert report["monthly_price"] == 29 and report["usage_this_period"]["decisions"] == 0


def test_period_outage_preserves_invoices(db_client, subscription):
    _, headers, provider, _ = subscription
    provider.subscription_summary.side_effect = OSError()
    provider.invoices.return_value = [{"amount": 14900}]
    report = db_client.get("/v1/account/billing", headers=headers).json()
    assert report["billing_period_end"] is None and report["invoices"] == [{"amount": 14900}]


def test_signed_portal_resume_supersedes_cancel_but_stale_event_does_not(db_client, subscription, monkeypatch):
    from uuid import uuid4
    from tests.test_billing import _send_event

    tid, owner, _, _ = subscription
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_pro")
    assert db_client.post("/v1/account/cancel", headers=owner).is_success
    now = datetime.now(timezone.utc)
    data = {"id": "sub_test", "customer_id": "ctm_test", "status": "active", "scheduled_change": None,
            "custom_data": {"tenant_id": tid}, "items": [{"price": {"id": "pri_pro"}}]}
    for seconds, still_cancelled in [(-5, True), (1, False)]:
        event = {"event_id": str(uuid4()), "event_type": "subscription.updated",
                 "occurred_at": (now + timedelta(seconds=seconds)).isoformat(), "data": data}
        assert _send_event(db_client, monkeypatch, event).is_success
        info = db_client.get("/v1/account/billing", headers=owner).json()
        assert bool(info["effective_until"]) == still_cancelled and info["current_plan"] == "pro"


def test_overlapping_cancel_requests_converge(db_client, subscription):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    _, owner, provider, end = subscription
    overlap = Barrier(2)
    async def confirm(_subscription):
        await asyncio.to_thread(overlap.wait, 8)
        return end
    provider.cancel_subscription.side_effect = confirm
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: db_client.post("/v1/account/cancel", headers=owner), range(2)))
    assert all(r.status_code == 200 for r in responses)
    assert responses[0].json() == responses[1].json()
