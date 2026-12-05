"""Measure scoring latency using a newly provisioned trial tenant."""
import asyncio
import os
import sys
from getpass import getpass
from pathlib import Path
from uuid import uuid4

import httpx

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.dlj_latency_bench import BASE, measure


async def main() -> None:
    admin_key = os.getenv("ADMIN_API_KEY") or getpass("Admin API key: ").strip()
    tenant = "bench-" + uuid4().hex
    async with httpx.AsyncClient(base_url=BASE) as client:
        response = await client.post(
            "/v1/admin/api-keys", headers={"X-Admin-Key": admin_key},
            json={"tenant_id": tenant, "tenant_name": tenant},
        )
        response.raise_for_status()
    await measure(BASE, response.json()["api_key"])


if __name__ == "__main__":
    asyncio.run(main())
