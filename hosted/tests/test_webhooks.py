from uuid import UUID

from fastapi.testclient import TestClient


def public_dns(monkeypatch) -> None:
    import jm_hosted.webhook_destination as module
    monkeypatch.setattr(module.socket, "getaddrinfo", lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 443))])


def create(client: TestClient, headers: dict[str, str], space_id: str) -> dict:
    response = client.post(f"/v1/spaces/{space_id}/webhooks", headers=headers,
                           json={"url": "https://example.test/hook", "events": ["CONFIRM", "OVERRIDE"]})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_returns_secret_once(client: TestClient, headers: dict[str, str], created_space: str, monkeypatch) -> None:
    public_dns(monkeypatch)
    body = create(client, headers, created_space)
    assert UUID(body["id"]) and body["signing_secret"]


def test_list_does_not_expose_secret(client: TestClient, headers: dict[str, str], created_space: str, monkeypatch) -> None:
    public_dns(monkeypatch)
    create(client, headers, created_space)
    body = client.get(f"/v1/spaces/{created_space}/webhooks", headers=headers).json()
    assert len(body["items"]) == 1 and "signing_secret" not in body["items"][0]


def test_patch_toggles_active(client: TestClient, headers: dict[str, str], created_space: str, monkeypatch) -> None:
    public_dns(monkeypatch)
    hook = create(client, headers, created_space)
    response = client.patch(f"/v1/spaces/{created_space}/webhooks/{hook['id']}", headers=headers, json={"active": False})
    assert response.status_code == 200 and response.json()["active"] is False


def test_delete_is_soft(client: TestClient, headers: dict[str, str], created_space: str, monkeypatch) -> None:
    public_dns(monkeypatch)
    hook = create(client, headers, created_space)
    response = client.delete(f"/v1/spaces/{created_space}/webhooks/{hook['id']}", headers=headers)
    assert response.status_code == 200 and response.json()["active"] is False


def test_non_https_is_rejected(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    response = client.post(f"/v1/spaces/{created_space}/webhooks", headers=headers,
                           json={"url": "http://example.test/hook", "events": ["CONFIRM"]})
    assert response.status_code == 422


def test_private_destination_is_rejected(client: TestClient, headers: dict[str, str], created_space: str) -> None:
    response = client.post(f"/v1/spaces/{created_space}/webhooks", headers=headers,
                           json={"url": "https://127.0.0.1/hook", "events": ["CONFIRM"]})
    assert response.status_code == 422


def test_offline_registration_does_not_resolve(client, headers, created_space, monkeypatch):
    import socket
    import pytest
    monkeypatch.setenv("ENTERPRISE_NO_EGRESS", "1")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: pytest.fail("unexpected DNS"))
    response = client.post(f"/v1/spaces/{created_space}/webhooks", headers=headers,
                           json={"url": "https://callback.example/hook", "events": ["CONFIRM"]})
    assert response.status_code == 503
