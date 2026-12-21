"""Hosted deployment configuration, lifespan, and readiness contracts."""
import pytest
from fastapi.testclient import TestClient
from jm_hosted.main import create_app
from tests.p3_helpers import space, tenant

REQUIRED = ("DATABASE_URL", "KEY_PEPPER", "ZDR_MASTER_KEY", "CURSOR_SIGNING_KEY",
            "OPERATOR_TOKEN", "JM_DB_SCHEMA", "JM_PURGE_JOURNAL_URL")


@pytest.fixture
def configured(migrated_url, api_environment, monkeypatch):
    monkeypatch.setenv("JM_DB_SCHEMA", "jm")
    monkeypatch.setenv("JM_ENV", "production")


@pytest.mark.parametrize("name", REQUIRED)
def test_missing_setting_blocks_startup(configured, monkeypatch, name):
    monkeypatch.delenv(name)
    with pytest.raises(RuntimeError, match=name), TestClient(create_app()):
        pytest.fail("misconfigured app served requests")


def test_all_errors_reported_at_startup_and_readiness(configured, monkeypatch):
    for name in REQUIRED:
        monkeypatch.delenv(name)
    app = create_app()
    with pytest.raises(RuntimeError) as error, TestClient(app):
        pytest.fail("expected startup failure")
    assert all(name in str(error.value) for name in REQUIRED)
    # Without the lifespan context TestClient simulates an incorrectly started ASGI server.
    with_lifespan_bypassed = TestClient(app)
    response = with_lifespan_bypassed.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "misconfigured", "stage": "configuration", "missing": sorted(REQUIRED)}
    assert with_lifespan_bypassed.get("/v1/spaces").status_code == 503
    with_lifespan_bypassed.close()


def test_invalid_values_reported_together(configured, monkeypatch, migrated_url):
    monkeypatch.setenv("KEY_PEPPER", "x" * 15)
    monkeypatch.setenv("ZDR_MASTER_KEY", "x" * 31)
    monkeypatch.setenv("CURSOR_SIGNING_KEY", " " + "x" * 31)
    monkeypatch.setenv("JM_DB_SCHEMA", "public")
    monkeypatch.setenv("JM_PURGE_JOURNAL_URL", migrated_url)
    with pytest.raises(RuntimeError) as error, TestClient(create_app()):
        pytest.fail("invalid configuration")
    for name in ("KEY_PEPPER", "ZDR_MASTER_KEY", "CURSOR_SIGNING_KEY", "JM_DB_SCHEMA", "JM_PURGE_JOURNAL_URL"):
        assert name in str(error.value)
    assert migrated_url not in str(error.value)


def test_required_settings_are_snapshotted(configured, monkeypatch):
    with TestClient(create_app()) as api:
        for name in REQUIRED:
            monkeypatch.delenv(name)
        assert api.get("/health").json()["status"] == "ok"
        _, owner = tenant(api)
        assert space(api, owner)


def test_optional_paddle_key_can_be_absent(configured, monkeypatch):
    monkeypatch.delenv("PADDLE_API_KEY", raising=False)
    with TestClient(create_app()) as api:
        assert api.get("/health").status_code == 200
        tid, owner = tenant(api)
        assert api.post(f"/v1/tenants/{tid}/plan", headers=owner, json={"plan": "pro"}).status_code == 200
        result = api.post(f"/v1/tenants/{tid}/checkout", headers=owner)
        assert result.status_code == 503 and result.json()["detail"] == "Paddle billing disabled"


def test_lifespan_loads_environment_at_startup(configured, monkeypatch):
    app = create_app()
    monkeypatch.delenv("KEY_PEPPER")
    with pytest.raises(RuntimeError, match="KEY_PEPPER"), TestClient(app):
        pytest.fail("startup used stale configuration")
    probe = TestClient(app)
    assert probe.get("/health").json() == {"status": "misconfigured", "stage": "configuration", "missing": ["KEY_PEPPER"]}
    probe.close()
