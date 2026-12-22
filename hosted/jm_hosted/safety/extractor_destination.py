"""Bounded, pinned HTTPS for extractor readiness and provider delivery."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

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


async def send(
    method: str, url: str, token: str, timeout: float, payload: dict[str, Any] | None = None,
    authorize_dispatch: Callable[[], Awaitable[None]] | None = None,
) -> bytes:
    """Resolve once per call and preserve the original TLS and HTTP authority."""
    async with asyncio.timeout(timeout):
        target, address = await resolve(url)
        headers = {
            "User-Agent": "JM-Extractor/1.0.0",
            "Host": target.netloc.decode("ascii"),
            "Accept-Encoding": "identity",
            "Authorization": "Bearer " + token,
        }
        async with httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=5),
        ) as client:
            if authorize_dispatch is not None:
                await authorize_dispatch()
            async with client.stream(
                method,
                target.copy_with(host=address),
                json=payload,
                headers=headers,
                extensions={"sni_hostname": target.raw_host.decode("ascii")},
            ) as response:
                if (
                    not response.is_success
                    or response.headers.get("content-encoding", "identity")
                    != "identity"
                ):
                    raise ValueError("Invalid extractor response")
                if int(response.headers.get("content-length", "0")) > MAX_BYTES:
                    raise ValueError("Invalid extractor response")
                body = bytearray()
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > MAX_BYTES:
                        raise ValueError("Invalid extractor response")
                    body.extend(chunk)
                return bytes(body)


async def probe_destination(url: str, token: str, timeout: float) -> bool:
    try:
        await send("HEAD", url, token, timeout)
    except (ValueError, OSError, TimeoutError, httpx.HTTPError, httpx.InvalidURL):
        return False
    return True
