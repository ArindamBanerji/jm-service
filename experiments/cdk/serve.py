"""Co-host the synthetic demo on Railway with the existing JM/DLJ lifespan."""

from starlette.types import Receive, Scope, Send

from combined_app import app as combined
from experiments.cdk.live_adapter import app as demo


async def app(scope: Scope, receive: Receive, send: Send) -> None:
    if scope["type"] == "http" and scope["path"] in {"/cdk/live/score", "/cdk/live/verify"}:
        await demo(scope, receive, send)
    else:
        await combined(scope, receive, send)
