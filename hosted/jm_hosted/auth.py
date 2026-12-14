"""Temporary fixture credentials, replaced by JM-3 database authentication."""
from fastapi import Header, HTTPException, Request

async def tenant_id(request: Request, x_api_key: str | None = Header(default=None)) -> str:  # type: ignore[type-arg]
    scoped_tenant = getattr(request.state, "tenant_id", None)
    if scoped_tenant is not None:
        return str(scoped_tenant)
    if getattr(request.app.state, "store", None) is not None:
        raise HTTPException(status_code=401, detail="Invalid API key")
    if request.app.state.settings.jm_env != "development":
        raise HTTPException(status_code=401, detail="Invalid API key")
    fixtures = {"demo-owner-a": "tenant-a", "demo-owner-b": "tenant-b"}
    tenant = fixtures.get(x_api_key or "")
    if tenant is None:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return tenant

def require_role(request: Request, allowed: set[str]) -> None:  # type: ignore[type-arg]
    if getattr(request.app.state, "store", None) is not None and getattr(request.state, "key_role", None) not in allowed:
        raise HTTPException(status_code=403, detail="Insufficient key role")
