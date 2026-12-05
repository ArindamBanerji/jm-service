"""Serve hosted JM and DLJ on one port, preserving each app's own routes."""

from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from jm_hosted.main import app as jm_app
from jm_service import app as dlj_app


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(jm_app.router.lifespan_context(jm_app))
        await stack.enter_async_context(dlj_app.router.lifespan_context(dlj_app))
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/jm", jm_app)
app.mount("/", dlj_app)
