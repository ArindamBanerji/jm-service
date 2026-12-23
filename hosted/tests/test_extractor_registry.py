"""Exercise scoped registration, custody and pinned readiness without external calls."""

import asyncio
import socket
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet

from jm_hosted.billing.tiers import TIERS
from jm_hosted.db.models import extractor_credentials, extractor_registrations
from jm_hosted.safety import extractor_destination
from jm_hosted.safety.extractor_credentials import (
    Binding,
    CredentialUnavailable,
    decrypt,
)
from tests.ops_helpers import set_plan
from tests.p3_helpers import tenant
from tests.test_expertise_policy import Desk, expertise_desk as expertise_desk
from tests.test_expertise_scan import Pilot, expertise_pilot as expertise_pilot
from tests.test_replay_fix import rows

TOKEN = "synthetic-test-token"


@dataclass
class Registry:
    d: Desk
    cfg: dict[str, Any]

    @property
    def url(self) -> str:
        return self.d.base + "/extractors"

    def register(self) -> dict[str, Any]:
        reply = self.d.client.post(self.url, headers=self.d.headers, json=self.cfg)
        assert reply.status_code == 201, reply.text
        return dict(reply.json())

    def provision(self, revision: int = 1, token: str = TOKEN) -> dict[str, Any]:
        reply = self.d.client.put(
            self.url + "/remote/credential",
            headers=self.d.headers,
            json={
                "value": token,
                "expected_revision": revision,
                "credential_ref": self.cfg["credential_ref"],
            },
        )
        assert reply.is_success, reply.text
        return dict(reply.json())

    def health(self) -> dict[str, Any]:
        reply = self.d.client.get(self.url + "/remote/health", headers=self.d.headers)
        assert reply.is_success, reply.text
        return dict(reply.json())


@pytest.fixture
def registry(pilot: Pilot, monkeypatch: pytest.MonkeyPatch) -> Registry:
    d = pilot.d
    policy_url = d.base + "/expertise/policy"
    policy = d.client.get(policy_url, headers=d.headers).json()
    assert d.client.put(
        policy_url, headers=d.headers, json={**policy, "external_extraction": True}
    ).is_success
    monkeypatch.setenv("JM_EXTRACTOR_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("JM_PREVIOUS_EXTRACTOR_KEYS", raising=False)
    original = socket.getaddrinfo

    def resolve(host: str, *args: Any, **kwargs: Any) -> Any:
        return original(
            "93.184.216.34" if host == "extractor.example" else host, *args, **kwargs
        )

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    return Registry(
        d,
        dict(
            name="remote",
            version="1.0.0",
            kind="webhook",
            formats=["structured"],
            destination="https://extractor.example/health",
            credential_ref=str(uuid4()),
            region="us",
            retention_days=0,
            source_refs=[pilot.ref],
        ),
    )


def test_register_deterministic_always_available(registry: Registry) -> None:
    d, url = registry.d, registry.url
    assert d.client.get(url + "/deterministic/health", headers=d.headers).json()["ok"]
    assert (
        d.client.post(
            url, headers=d.headers, json={**registry.cfg, "name": "deterministic"}
        ).status_code
        == 409
    )


def test_register_plugin_owner_only(registry: Registry) -> None:
    d = registry.d
    assert d.client.post(registry.url, json=registry.cfg).status_code == 401
    if d.url:
        key = d.client.post(
            f"/v1/tenants/{d.tenant}/keys", headers=d.headers, json={"role": "verifier"}
        ).json()["api_key"]
        assert (
            d.client.post(
                registry.url,
                headers={"Authorization": "Bearer " + key},
                json=registry.cfg,
            ).status_code
            == 403
        )
    assert registry.register()["revision"] == 1
    assert (
        d.client.post(registry.url, headers=d.headers, json=registry.cfg).status_code
        == 409
    )


def test_list_includes_builtin_and_registered(registry: Registry) -> None:
    registry.register()
    response = registry.d.client.get(registry.url, headers=registry.d.headers)
    assert {x["name"] for x in response.json()} == {
        "deterministic",
        "structured_row",
        "transcript_turn",
        "remote",
    }


def test_deregister_removes_plugin(registry: Registry) -> None:
    registry.register()
    registry.provision()
    d = registry.d
    assert (
        d.client.delete(registry.url + "/remote", headers=d.headers).status_code == 204
    )
    assert (
        d.client.get(registry.url + "/remote/health", headers=d.headers).status_code
        == 404
    )
    assert not rows(d, extractor_credentials) and not rows(d, extractor_registrations)
    registry.register()
    registry.provision()
    assert d.client.delete(d.base, headers=d.headers).is_success
    assert not rows(d, extractor_credentials) and not rows(d, extractor_registrations)


def test_credential_encrypted_at_rest(registry: Registry) -> None:
    registry.register()
    registry.provision()
    saved = rows(registry.d, extractor_credentials)[0]
    ciphertext = saved["encrypted_value"]
    assert isinstance(ciphertext, bytes) and TOKEN.encode() not in ciphertext
    binding = Binding(
        registry.d.tenant,
        registry.d.sid,
        saved["registration_id"],
        "webhook",
        saved["destination_bound"],
        saved["credential_ref"],
    )
    assert decrypt(binding, ciphertext) == TOKEN
    registry.provision(2, "rotated")
    assert (
        decrypt(binding, rows(registry.d, extractor_credentials)[0]["encrypted_value"])
        == "rotated"
    )


def test_credential_never_in_response(
    registry: Registry, caplog: pytest.LogCaptureFixture
) -> None:
    registration, provisioned = registry.register(), registry.provision()
    listed = registry.d.client.get(registry.url, headers=registry.d.headers).json()
    assert all(
        "credential" not in str(r) and TOKEN not in str(r)
        for r in (registration, provisioned, listed)
    )
    assert TOKEN not in caplog.text


def test_credential_bound_to_tenant(registry: Registry) -> None:
    registry.register()
    registry.provision()
    d = registry.d
    other, headers = (
        tenant(d.client) if d.url else ("tenant-b", {"X-API-Key": "demo-owner-b"})
    )
    set_plan(d.client, other, "pro")
    d.state.entity_feature_tenants.add(other)
    assert (
        d.client.get(registry.url + "/remote/health", headers=headers).status_code
        == 404
    )
    saved = rows(d, extractor_credentials)[0]
    binding = Binding(
        other,
        d.sid,
        saved["registration_id"],
        "webhook",
        saved["destination_bound"],
        saved["credential_ref"],
    )
    with pytest.raises(CredentialUnavailable):
        decrypt(binding, saved["encrypted_value"])


def test_credential_bound_to_destination(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry.register()
    registry.provision()
    d = registry.d
    saved = rows(d, extractor_credentials)[0]
    monkeypatch.setitem(TIERS, "free", TIERS["pro"])
    config = d.client.get("/v1/spaces", headers=d.headers).json()["items"][0]["config"]
    other = d.client.post(
        "/v1/spaces", headers=d.headers, json={**config, "name": "Second"}
    )
    assert other.status_code == 201
    other_base = "/v1/spaces/" + other.json()["id"]
    assert d.client.put(
        other_base + "/expertise/policy", headers=d.headers, json={"enabled": True}
    ).is_success
    assert (
        d.client.get(
            other_base + "/extractors/remote/health", headers=d.headers
        ).status_code
        == 404
    )
    for space, dest in (
        (d.sid, "https://extractor.example/other"),
        (str(uuid4()), saved["destination_bound"]),
    ):
        with pytest.raises(CredentialUnavailable):
            decrypt(
                Binding(
                    d.tenant,
                    space,
                    saved["registration_id"],
                    "webhook",
                    dest,
                    saved["credential_ref"],
                ),
                saved["encrypted_value"],
            )
    registry.cfg.update(
        destination="https://extractor.example/new", expected_revision=2
    )
    registry.register()
    assert rows(d, extractor_credentials)[0]["encrypted_value"] is None
    assert not registry.health()["ok"]


def rejected(r: Registry, url: str) -> None:
    reply = r.d.client.post(
        r.url, headers=r.d.headers, json={**r.cfg, "destination": url}
    )
    assert reply.status_code == 422 and not rows(r.d, extractor_registrations)


def test_ssrf_reject_private_ip(registry: Registry) -> None:
    for host in ("10.0.0.1", "172.16.0.1", "192.168.1.10"):
        rejected(registry, "https://" + host)


def test_ssrf_reject_localhost(registry: Registry) -> None:
    for host in ("localhost", "127.0.0.1", "[::1]"):
        rejected(registry, "https://" + host)


def test_ssrf_reject_metadata_endpoint(registry: Registry) -> None:
    rejected(registry, "https://169.254.169.254")


def test_health_unhealthy_when_key_missing(
    registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry.register()
    registry.provision()
    seen: list[httpx.Request] = []

    def respond(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, stream=httpx.ByteStream(b"ok"))

    client = httpx.AsyncClient

    def mock_client(**kwargs: Any) -> httpx.AsyncClient:
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        return client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    assert registry.health()["ok"] and registry.health()["ok"]
    assert len(seen) == 1 and seen[0].url.host == "93.184.216.34"
    assert (
        seen[0].headers["host"]
        == seen[0].extensions["sni_hostname"]
        == "extractor.example"
    )
    monkeypatch.delenv("JM_EXTRACTOR_ENCRYPTION_KEY")
    assert not registry.health()["ok"] and len(seen) == 1
    for status, size in ((302, 0), (200, extractor_destination.MAX_BYTES + 1)):

        def fail_response(req: httpx.Request) -> httpx.Response:
            return httpx.Response(status, stream=httpx.ByteStream(b"x" * size))

        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **kw: client(transport=httpx.MockTransport(fail_response), **kw),
        )
        assert not asyncio.run(
            extractor_destination.probe_destination(
                registry.cfg["destination"], TOKEN, 1
            )
        )
