"""Authenticated, tenant-bound Paddle checkout is never an immediate upgrade."""
import pytest

from tests.ops_helpers import account
from tests.test_billing import FakePaddle, _activate


@pytest.mark.parametrize("tier", ["starter", "pro"])
def test_checkout_binds_tenant_and_replays(db_client, monkeypatch, tier):
    tid, headers = account(db_client, "free")
    monkeypatch.setenv(f"PADDLE_{tier.upper()}_PRICE_ID", f"pri_{tier}")
    gateway = FakePaddle()
    db_client.app.state.paddle_gateway = gateway
    for _ in range(2):
        result = db_client.post("/v1/billing/checkout", headers=headers, json={"tier": tier})
        assert result.status_code == 200 and result.json()["checkout_url"] == "https://checkout.paddle.test/fixture"
    assert [c for c in gateway.calls if c[0] == "checkout"] == [("checkout", "ctm_fixture", tid, tier)]
    assert db_client.get("/v1/usage", headers=headers).json()["tier"] == "free"


def test_missing_price(db_client, monkeypatch):
    _, headers = account(db_client, "free")
    monkeypatch.delenv("PADDLE_STARTER_PRICE_ID", raising=False)
    assert db_client.post("/v1/billing/checkout", headers=headers, json={"tier":"starter"}).json() == {
        "checkout_url": None, "message":"Contact sales"}


def test_current_plan(db_client):
    _, headers = account(db_client, "starter")
    assert db_client.post("/v1/billing/checkout", headers=headers, json={"tier":"starter"}).json() == {
        "checkout_url": None, "message":"Already on this plan"}


def test_checkout_requires_authentication(db_client):
    assert db_client.post("/v1/billing/checkout", json={"tier":"pro"}).status_code == 401


def test_signed_starter_activation(db_client, monkeypatch):
    tid, h = account(db_client, "free")
    monkeypatch.setenv("PADDLE_STARTER_PRICE_ID", "pri_starter")
    _activate(db_client, monkeypatch, tid, h, FakePaddle(), "starter")
    assert db_client.get("/v1/usage", headers=h).json()["tier"] == "starter"
