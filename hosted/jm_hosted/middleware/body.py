"""Use Starlette's cached Request body and its built-in downstream receive replay."""
from fastapi import HTTPException
from jm_hosted._typing import Request


class BodyReader:
    @staticmethod
    async def read(request: Request, *, limit: int | None = None,
                   detail: str = "Request body too large") -> bytes:
        cached: bytes | None = getattr(request.state, "jm_body", None)
        if cached is None:
            if limit is None:
                # Starlette replays this cache when call_next creates a new Request.
                cached = await request.body()
            else:
                # Bounded webhook/drain handlers are terminal consumers.
                buffer = bytearray()
                async for chunk in request.stream():
                    if len(buffer) + len(chunk) > limit:
                        raise HTTPException(413, detail)
                    buffer.extend(chunk)
                cached = bytes(buffer)
            request.state.jm_body = cached
        if limit is not None and len(cached) > limit:
            raise HTTPException(413, detail)
        return cached
