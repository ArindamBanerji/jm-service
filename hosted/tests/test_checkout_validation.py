"""Checkout request shape and Paddle validation diagnostics, without network calls."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from paddle_billing.Entities.Shared.CollectionMode import CollectionMode
from paddle_billing.Client import Client
from paddle_billing.Exceptions.ApiError import ApiError as PaddleApiError, FieldError
from paddle_billing.Undefined import Undefined
from requests import Response
from sqlalchemy import select

from jm_hosted.billing.paddle import PaddleGateway, paddle_error_details
from jm_hosted.db.models import checkout_intents
from tests.p3_helpers import tenant


def _validation_error() -> PaddleApiError:
    response = Response()
    response.status_code = 400
    response._content = b'{"error":{"code":"validation_error"},"meta":{"request_id":"req_test"}}'
    return PaddleApiError(response, "request_error", "validation_error",
                          "Request doesn't pass validation.",
                          "https://developer.paddle.com/errors", FieldError("status", "address_id required"))


def test_checkout_lets_paddle_set_draft_status(monkeypatch: pytest.MonkeyPatch) -> None:
    operations = []

    def create(operation):
        operations.append(operation)
        return SimpleNamespace(id="txn_test", checkout=SimpleNamespace(url="https://checkout.example.test/pay"))

    fake = SimpleNamespace(transactions=SimpleNamespace(create=create))
    gateway = object.__new__(PaddleGateway)
    gateway._prices = {"pro": "pri_test"}
    monkeypatch.setattr(PaddleGateway, "client", property(lambda self: fake))

    result = asyncio.run(gateway.create_checkout("ctm_test", "tenant-test", "pro"))
    assert result == ("txn_test", "https://checkout.example.test/pay")
    assert len(operations) == 1
    operation = operations[0]
    assert isinstance(operation.status, Undefined)
    assert operation.customer_id == "ctm_test"
    assert operation.collection_mode == CollectionMode.Automatic
    assert operation.items[0].price_id == "pri_test"
    assert operation.items[0].quantity == 1
    assert operation.custom_data.data == {"tenant_id": "tenant-test", "plan": "pro"}
    encoded = json.loads(Client.serialize_json_payload(operation))
    assert "status" not in encoded and "address_id" not in encoded


def test_gateway_logs_parsed_field_errors(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    error = _validation_error()

    def create(_operation):
        raise error

    gateway = object.__new__(PaddleGateway)
    gateway._prices = {"pro": "pri_test"}
    monkeypatch.setattr(PaddleGateway, "client", property(
        lambda self: SimpleNamespace(transactions=SimpleNamespace(create=create))))
    with caplog.at_level("ERROR", logger="jm_hosted.billing"), pytest.raises(PaddleApiError) as caught:
        asyncio.run(gateway.create_checkout("ctm_test", "tenant-test", "pro"))
    assert caught.value is error
    assert paddle_error_details(error)["field_errors"] == [
        {"field": "status", "message": "address_id required"}]
    assert "address_id required" in caplog.text


def test_checkout_returns_502_with_paddle_fields(db_client, monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_id, headers = tenant(db_client)
    error = _validation_error()
    monkeypatch.setenv("PADDLE_PRO_PRICE_ID", "pri_test")

    class FailingGateway:
        async def create_customer(self, email: str) -> str:
            assert email.endswith("@example.test")
            return "ctm_test"

        async def create_checkout(self, customer_id: str, tenant: str, plan: str, operation_id=None):
            assert (customer_id, tenant, plan) == ("ctm_test", tenant_id, "pro")
            raise error

    db_client.app.state.paddle_gateway = FailingGateway()
    assert db_client.post(f"/v1/tenants/{tenant_id}/plan", headers=headers,
                          json={"plan": "pro"}).status_code == 200
    response = db_client.post(f"/v1/tenants/{tenant_id}/checkout", headers=headers)
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["error"] == "paddle_checkout_failed"
    assert detail["code"] == "validation_error"
    assert detail["status_code"] == 400
    assert detail["request_id"] == "req_test"
    assert detail["field_errors"] == [{"field": "status", "message": "address_id required"}]

    async def count_intents() -> int:
        async with db_client.app.state.store.sessions() as session:
            return len((await session.execute(select(checkout_intents).where(
                checkout_intents.c.tenant_id == tenant_id))).all())

    assert asyncio.run(count_intents()) == 0
