"""Concurrent local webhook receiver for a public HTTPS tunnel."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

from aiohttp import web


@dataclass(frozen=True)
class ReceivedWebhook:
    at: datetime
    event_id: str
    body: bytes
    signature: str
    timestamp: str


class MockWebhookReceiver:
    def __init__(self, *, port: int = 9999, delay: float = 0.0, status: int = 200) -> None:
        self.port = port
        self.delay = delay
        self.status = status
        self.events: list[ReceivedWebhook] = []
        self._condition = asyncio.Condition()
        self._runner: web.AppRunner | None = None
        self.bound_port: int | None = None

    async def _receive(self, request: web.Request) -> web.Response:
        body = await request.read()
        event = ReceivedWebhook(datetime.now(timezone.utc),
                                request.headers.get("X-JM-Event-ID", ""), body,
                                request.headers.get("X-JM-Signature", ""),
                                request.headers.get("X-JM-Timestamp", ""))
        async with self._condition:
            self.events.append(event)
            self._condition.notify_all()
        if self.delay:
            await asyncio.sleep(self.delay)
        return web.Response(status=self.status, text="ok" if self.status < 300 else "error")

    async def start(self) -> None:
        app = web.Application()
        app.router.add_post("/", self._receive)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        try:
            site = web.TCPSite(self._runner, "127.0.0.1", self.port)
            await site.start()
            sockets = getattr(site._server, "sockets", [])
            self.bound_port = int(sockets[0].getsockname()[1]) if sockets else None
        except BaseException:
            await self._runner.cleanup()
            self._runner = None
            self.bound_port = None
            raise

    async def close(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def wait_for(self, count: int, timeout: float) -> list[ReceivedWebhook]:
        async with self._condition:
            await asyncio.wait_for(self._condition.wait_for(lambda: len(self.events) >= count), timeout)
            return list(self.events)

    async def __aenter__(self) -> MockWebhookReceiver:
        await self.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()
