"""Factor-importance proof groups for JM-V2-08."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from jm_hosted.config import Settings
from jm_hosted.main import create_app
from jm_hosted.routers import entity_importance
from jm_hosted.scoring.entity_importance import project_importance
from jm_hosted.scoring.scorer_wrapper import build_scorer


@pytest.fixture
def importance_client(api_environment: None) -> Iterator[TestClient]:
    settings = Settings().model_copy(update={"entity_features_enabled": True})
    app = create_app(in_memory=True, settings=settings)
    # This branch owns the test mount; the shared application mount is left to
    # the V2-07 serial join.
    app.include_router(entity_importance.router, prefix="/v1")
    with TestClient(app) as client:
        yield client


def _space(client: TestClient, key: str = "demo-owner-a") -> UUID:
    response = client.post("/v1/spaces", headers={"X-API-Key": key}, json={
        "name": "importance-proof", "categories": ["routine", "repair"],
        "actions": ["use", "skip"], "factors": ["alpha", "beta", "gamma"],
        "oracle_policy": "reported", "prior": [0.2] * 12})
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


def _entity(client: TestClient, space: UUID, key: str = "demo-owner-a") -> UUID:
    response = client.post("/v1/entities", headers={"X-API-Key": key}, json={
        "entity_type": "customer", "space_id": str(space), "state": {"alpha": 0.5}})
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


def _scorer(client: TestClient, space: UUID, current: np.ndarray, support: int = 20) -> None:
    app = cast(Any, client).app
    scorer = build_scorer(app.state.spaces[("tenant-a", space)].config)
    scorer.mu = current
    app.state.scorers[("tenant-a", space)] = scorer
    app.state.entity_epochs.create(
        tenant_id="tenant-a", space_id=space, categories=["routine", "repair"],
        actions=["use", "skip"], factors=["alpha", "beta", "gamma"],
        expressions={}, prior=[0.2] * 12)
    app.state.entity_epochs.activate("tenant-a", space, 0, expected_epoch=None)
    scorer._verified_count[0] = support


def test_known_tensor_ranks_exact_displacement() -> None:
    result = project_importance(
        np.array([[[0.8, 0.4, 0.2], [0.6, 0.4, 0.8]]]),
        [0.2, 0.2, 0.2, 0.2, 0.2, 0.2], factors=["alpha", "beta", "gamma"],
        category="routine", supported_final_count=20)
    assert [(item.factor, item.displacement) for item in result.items] == [
        ("alpha", pytest.approx(0.5)), ("gamma", pytest.approx(0.3)), ("beta", pytest.approx(0.2))]


def test_insufficient_support_returns_empty_ranking() -> None:
    result = project_importance(np.full((1, 2, 2), 0.8), [0.2] * 4,
                                factors=["a", "b"], category="routine", supported_final_count=19)
    assert result.items == ()


def test_zero_displacement_is_stably_ranked() -> None:
    result = project_importance(np.full((1, 1, 2), 0.2), [0.2, 0.2],
                                factors=["zeta", "alpha"], category="routine", supported_final_count=20)
    assert [item.factor for item in result.items] == ["alpha", "zeta"]
    assert all(item.displacement == 0 for item in result.items)


def test_raw_factor_observations_and_flags_are_preserved() -> None:
    result = project_importance(np.array([[[0.7, 0.3]]]), [0.2, 0.2],
                                factors=["raw_a", "raw_b"], category="routine",
                                supported_final_count=20, missing_flags={"raw_b": True},
                                default_flags={"raw_a": True})
    assert result.items[0].factor == "raw_a"
    assert result.items[0].defaulted is True
    assert result.items[1].missing is True


def test_route_scopes_tenant_and_returns_projection(importance_client: TestClient) -> None:
    space = _space(importance_client)
    entity = _entity(importance_client, space)
    _scorer(importance_client, space, np.full((2, 2, 3), 0.8))
    response = importance_client.get(
        f"/v1/spaces/{space}/entities/{entity}/importance?category=routine",
        headers={"X-API-Key": "demo-owner-a"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["supported_final_count"] == 20
    assert body["items"][0]["factor"] == "alpha"

    foreign = importance_client.get(
        f"/v1/spaces/{space}/entities/{entity}/importance?category=routine",
        headers={"X-API-Key": "demo-owner-b"})
    assert foreign.status_code == 403


def test_purge_and_epoch_isolation(importance_client: TestClient) -> None:
    space = _space(importance_client)
    entity = _entity(importance_client, space)
    _scorer(importance_client, space, np.full((2, 2, 3), 0.8))
    wrong_epoch = importance_client.get(
        f"/v1/spaces/{space}/entities/{entity}/importance?category=routine&epoch=1",
        headers={"X-API-Key": "demo-owner-a"})
    assert wrong_epoch.status_code == 200
    assert wrong_epoch.json()["items"] == []

    assert importance_client.delete(f"/v1/entities/{entity}", headers={"X-API-Key": "demo-owner-a"}).status_code == 204
    erased = importance_client.get(
        f"/v1/spaces/{space}/importance/{entity}?category=routine",
        headers={"X-API-Key": "demo-owner-a"})
    assert erased.status_code == 404
