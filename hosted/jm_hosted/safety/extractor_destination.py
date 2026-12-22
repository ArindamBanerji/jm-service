"""Bounded, pinned HTTPS for extractor readiness and future provider transports."""

import asyncio

import httpx

from jm_hosted.webhook_destination import public_destination

MAX_BYTES = 1024 * 1024


async def resolve(url: str) -> tuple[httpx.URL, str]:
    parsed = httpx.URL(url)
    if parsed.query or parsed.host.rstrip(".").lower() == "localhost":
        raise ValueError("Invalid extractor destination")
    target, address = await asyncio.wait_for(
        asyncio.to_thread(public_destination, url), 5
    )
    return target, address


async def probe_destination(url: str, token: str, timeout: float) -> bool:
    async with asyncio.timeout(timeout):
        target, address = await resolve(url)
        headers = {
            "Host": target.netloc.decode("ascii"),
            "Accept-Encoding": "identity",
            "Authorization": "Bearer " + token,
        }
        async with httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=5),
        ) as client:
            async with client.stream(
                "GET",
                target.copy_with(host=address),
                headers=headers,
                extensions={"sni_hostname": target.raw_host.decode("ascii")},
            ) as response:
                if (
                    not response.is_success
                    or response.headers.get("content-encoding", "identity")
                    != "identity"
                ):
                    return False
                if int(response.headers.get("content-length", "0")) > MAX_BYTES:
                    return False
                size = 0
                async for chunk in response.aiter_raw():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        return False
                return True
