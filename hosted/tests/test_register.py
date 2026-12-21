"""Public owner-key registration contract."""
from __future__ import annotations

from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from tests.p3_helpers import score, space


def test_register_returns_free_owner_key_once(db_client: TestClient, caplog) -> None:
    response = db_client.post("/register", json={"email": "  New.User@Example.com  "})
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"api_key", "tenant_id", "tier", "decisions_per_month", "spaces"}
    assert body["api_key"].startswith("jm_sk_")
    assert UUID(body["tenant_id"])
    assert (body["tier"], body["decisions_per_month"], body["spaces"]) == ("free", 10_000, 1)
    assert response.headers["cache-control"] == "no-store"
    assert all(body["api_key"] not in record.message for record in caplog.records)


def test_register_duplicate_email_is_conflict(db_client: TestClient) -> None:
    email = "duplicate@example.com"
    assert db_client.post("/register", json={"email": email}).status_code == 201
    response = db_client.post("/register", json={"email": "DUPLICATE@EXAMPLE.COM"})
    assert response.status_code == 409
    assert response.json() == {"detail": "email already registered", "error": "conflict", "stage": "route"}
    assert "api_key" not in response.text


def test_register_rejects_existing_operator_email_case_insensitively(db_client: TestClient) -> None:
    operator = db_client.post("/v1/tenants", headers={"Authorization": "Bearer test-operator"},
                              json={"email": "Existing@Example.com"})
    assert operator.status_code == 201
    response = db_client.post("/register", json={"email": "existing@example.com"})
    assert response.status_code == 409
    assert response.json() == {"detail": "email already registered", "error": "conflict", "stage": "route"}


def test_register_invalid_email_is_422(db_client: TestClient) -> None:
    response = db_client.post("/register", json={"email": "not-an-email"})
    assert response.status_code == 422


def test_register_empty_body_is_422(db_client: TestClient) -> None:
    assert db_client.post("/register", json={}).status_code == 422


def test_registered_owner_key_can_score(db_client: TestClient) -> None:
    created = db_client.post("/register", json={"email": "scorer@example.com"})
    assert created.status_code == 201
    headers = {"Authorization": "Bearer " + created.json()["api_key"],
               "Idempotency-Key": str(uuid4())}
    sid = space(db_client, headers)
    result = score(db_client, headers, sid)
    assert UUID(result["receipt_id"])
    usage = db_client.get("/v1/usage", headers=headers)
    assert usage.status_code == 200
    assert usage.json()["plan"] == "free" and usage.json()["scored"] == 1


def test_register_sixth_request_from_same_ip_is_429(db_client: TestClient) -> None:
    for index in range(5):
        response = db_client.post("/register", json={"email": f"user{index}@example.com"})
        assert response.status_code == 201, response.text
    sixth = db_client.post("/register", json={"email": "user5@example.com"})
    assert sixth.status_code == 429
    assert int(sixth.headers["retry-after"]) > 0
    assert "api_key" not in sixth.text


def test_register_invalid_requests_also_consume_ip_limit(db_client: TestClient) -> None:
    for _ in range(5):
        assert db_client.post("/register", json={}).status_code == 422
    blocked = db_client.post("/register", json={"email": "later@example.com"})
    assert blocked.status_code == 429
