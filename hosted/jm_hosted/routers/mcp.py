"""Discover tools implemented by the JM MCP server."""
from typing import Any

from fastapi import APIRouter, Depends

from jm_hosted.auth import tenant_id
from jm_hosted.mcp_tools import tool_definitions

router = APIRouter(dependencies=[Depends(tenant_id)])


@router.get("/tools")
async def tools() -> dict[str, Any]:
    return {"tools": [{"name": name, **schema} for name, schema in tool_definitions().items()]}
