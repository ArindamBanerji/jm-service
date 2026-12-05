"""Time committed scoring requests over HTTP. Signup requires a mailbox you control."""
import asyncio
import os
import statistics
from getpass import getpass
from time import perf_counter
from uuid import uuid4

import httpx

BASE = os.getenv("DLJ_BASE_URL", "https://dlj.dakshineshwari.net")


async def measure(url: str, key: str) -> None:
    async with httpx.AsyncClient(base_url=url, headers={"X-Api-Key": key}) as client:
        project = await client.post("/v1/projects", json={
            "name": "Release timing", "public_domain_id": "release-timing", "categories": ["A", "B"],
            "factors": ["quality", "difficulty"], "actions": ["approve", "reject"]})
        project.raise_for_status()
        path = "/v1/projects/" + project.json()["id"]
        samples = []
        for i in range(31):
            started = perf_counter()
            response = await client.post(path + "/labels/batch", json={"request_key": uuid4().hex,
                "items": [{"label_id": f"score-{i}", "category": "A", "text": "Timing",
                           "factors": {"quality": .8, "difficulty": .2}}]})
            elapsed = (perf_counter() - started) * 1000
            response.raise_for_status()
            assert response.json()["batch_size"] == 1
            if i:
                samples.append(elapsed)
        pending = await client.get(path + "/next-batch")
        assert pending.json()["total_pending"] == 31
        median, p95 = statistics.median(samples), sorted(samples)[28]
        print(f"30 committed scoring writes over HTTP: median={median:.2f}ms p95={p95:.2f}ms", flush=True)
        assert median < 50 and p95 < 100, "Release latency budget exceeded"


async def main() -> None:
    email = os.getenv("DLJ_BENCH_EMAIL") or input("Signup email: ").strip()
    async with httpx.AsyncClient(base_url=BASE) as client:
        response = await client.post("/v1/auth/register", json={"email": email})
        response.raise_for_status()
        token = getpass("Confirmation code sent to your mailbox: ").strip()
        confirmed = await client.post("/v1/auth/confirm", json={"token": token})
        confirmed.raise_for_status()
    await measure(BASE, confirmed.json()["api_key"])


if __name__ == "__main__":
    asyncio.run(main())
