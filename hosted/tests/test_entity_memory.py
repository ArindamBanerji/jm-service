import asyncio
from uuid import uuid4

import pytest

from jm_hosted.entity_memory import EntityMemoryStore


pytestmark = pytest.mark.usefixtures("paid_memory_tenants")


@pytest.mark.parametrize("quality", [0.0, 0.25, 0.75, 1.0])
def test_update_accumulates(quality):
    async def run():
        store = EntityMemoryStore({})
        row = await store.update("s1", "supplier-a", quality)
        assert row.count == 1 and row.sum == quality and row.sum_sq == quality * quality
    asyncio.run(run())


def test_unknown_entity_shrinks_to_zero():
    async def run():
        assert await EntityMemoryStore({}).get_offset("s1", "missing") == 0.0
    asyncio.run(run())


def test_shrinkage_formula_and_global_mean():
    async def run():
        store = EntityMemoryStore({})
        await store.update("s1", "good", 1.0)
        await store.update("s1", "good", 1.0)
        await store.update("s1", "bad", 0.0)
        assert await store.get_global_mean("s1") == pytest.approx(2 / 3)
        assert await store.get_offset("s1", "good") == pytest.approx((2 / 7) * (1 / 3))
    asyncio.run(run())


def test_list_sorted_by_count():
    async def run():
        store = EntityMemoryStore({})
        for _ in range(3): await store.update("s1", "a", .8)
        await store.update("s1", "b", .2)
        assert [r.entity_id for r in await store.list_entities("s1")] == ["a", "b"]
    asyncio.run(run())


def test_quality_validation():
    async def run():
        with pytest.raises(ValueError): await EntityMemoryStore({}).update("s1", "x", 2)
        with pytest.raises(ValueError): EntityMemoryStore({}, kappa=-1)
    asyncio.run(run())


def test_score_response_contains_entity_fields(client, headers, created_space, sample_score_input):
    body = {**sample_score_input, "entity_id": "supplier-a"}
    result = client.post(f"/v1/spaces/{created_space}/score", headers=headers, json=body)
    assert result.status_code == 201, result.text
    assert result.json()["entity_offset"] == 0.0 and result.json()["entity_count"] == 0


def test_entity_memory_endpoints(client, headers, created_space):
    store = client.app.state.entity_memory
    asyncio.run(store.update(created_space, "supplier-a", .9))
    listed = client.get(f"/v1/spaces/{created_space}/entities", headers=headers)
    assert listed.status_code == 200 and listed.json()["entities"][0]["entity_id"] == "supplier-a"
    detail = client.get(f"/v1/spaces/{created_space}/entities/supplier-a", headers=headers)
    assert detail.status_code == 200 and detail.json()["count"] == 1


def test_empty_entity_memory_endpoint(client, headers, created_space):
    assert client.get(f"/v1/spaces/{created_space}/entities", headers=headers).json()["entities"] == []

# End of focused Entity Memory coverage.
