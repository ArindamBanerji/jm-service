"""Public pricing page and catalog contract tests."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_pricing_page_renders_200(client: TestClient) -> None:
    response = client.get("/jm/pricing")

    assert response.status_code == 200
    assert "Judgment Memory" in response.text
    assert "Compare plans" in response.text
    assert "Questions, answered." in response.text


def test_pricing_api_returns_all_five_tiers(client: TestClient) -> None:
    response = client.get("/jm/pricing/api")

    assert response.status_code == 200
    tiers = response.json()["tiers"]
    assert [tier["id"] for tier in tiers] == ["free", "starter", "pro", "business", "enterprise"]
    assert [(tier["price_cents"], tier["decisions_per_month"], tier["spaces"], tier["scans_per_month"])
            for tier in tiers] == [(0, 10_000, 1, 0), (4_900, 50_000, 5, 5),
                                   (14_900, 200_000, 15, 100), (39_900, 500_000, 25, 100),
                                   (None, None, None, None)]


def test_pricing_catalog_alias_is_public(client: TestClient) -> None:
    response = client.get("/pricing/catalog")

    assert response.status_code == 200
    assert [tier["id"] for tier in response.json()["tiers"]] == [
        "free", "starter", "pro", "business", "enterprise"
    ]


def test_every_pricing_tier_has_features(client: TestClient) -> None:
    tiers = client.get("/jm/pricing/api").json()["tiers"]

    assert all(tier["features"] for tier in tiers)
