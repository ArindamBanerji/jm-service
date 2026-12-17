"""Public pricing page and catalog contract tests."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_pricing_page_renders_200(client: TestClient) -> None:
    response = client.get("/jm/pricing")

    assert response.status_code == 200
    assert "Judgment Memory" in response.text
    assert "Compare plans" in response.text
    assert "Questions, answered." in response.text


def test_pricing_api_returns_all_four_tiers(client: TestClient) -> None:
    response = client.get("/jm/pricing/api")

    assert response.status_code == 200
    tiers = response.json()["tiers"]
    assert [tier["id"] for tier in tiers] == ["free", "builder", "team", "enterprise"]


def test_every_pricing_tier_has_features(client: TestClient) -> None:
    tiers = client.get("/jm/pricing/api").json()["tiers"]

    assert all(tier["features"] for tier in tiers)
