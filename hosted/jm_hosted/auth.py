"""Tenant and role dependencies consume the principal set at admission."""
from fastapi import Header, HTTPException
from jm_hosted._typing import Request
from fastapi.responses import Response


def is_exempt(api_key: str, prefixes: set[str]) -> bool:
    """Match a configured prefix against the issued key or its unwrapped body."""
    body = api_key.removeprefix("jm_sk_")
    for entry in prefixes:
        prefix = entry.strip()
        if prefix.startswith("jm_sk_"):
            if prefix != "jm_sk_" and api_key.startswith(prefix):
                return True
        elif prefix and body.startswith(prefix):
            return True
    return False


def _token(request: Request) -> str:
    values = request.headers.getlist("authorization") + request.headers.getlist("x-api-key")
    if len(values) != 1:
        return ""
    token = values[0].strip()
    if token[:7].lower() == "bearer ":
        token = token[7:].strip()
    return token if token and not any(c.isspace() for c in token) else ""


def router_path(request: Request, route_prefix: str) -> str:
    """Return the inner JM path for both included and mounted routers."""
    path = str(request.scope["path"])
    prefix = (route_prefix or request.scope.get("root_path", "")).rstrip("/")
    return path[len(prefix):] if prefix and path.startswith(prefix + "/") else path


async def authenticate(request: Request, *, route_prefix: str = "") -> Response | None:
    """Admit one hosted request in either deployment topology."""
    from jm_hosted.middleware.auth import authenticate as database_auth, authenticate_fixture
    from jm_hosted.middleware.tenant_rate import admit_tenant
    from jm_hosted.routers import health, register

    # These public static files can open in a new browser tab.
    public_pages = {"/jm/pricing", "/jm/pricing/api", "/jm/pricing/catalog", "/pricing/catalog",
                    "/docs/quickstart.html", "/docs/api.html",
                    "/docs/langchain.html", "/docs/docs.css"}
    if request.method in {"GET", "HEAD"} and (request.url.path in public_pages or
            router_path(request, route_prefix) == "/docs/quickstart"):
        return None
    store = request.app.state.store
    if store is None and not request.app.state.in_memory:
        return health.configuration_response(request)
    if router_path(request, route_prefix) == "/register":
        denial: Response | None = register.enforce_rate_limit(request)
        if denial is not None:
            return denial
    if store is None:
        fixture_denial = await authenticate_fixture(request)
        limit_denial = admit_tenant(request)
        return fixture_denial if fixture_denial is not None else limit_denial
    return await database_auth(request, store, route_prefix=route_prefix)


async def tenant_id(request: Request, x_api_key: str | None = Header(default=None)) -> str:
    principal = getattr(request.state, "authenticated_key", None)
    if principal is not None:
        return str(principal.tenant_id)
    scoped_tenant = getattr(request.state, "tenant_id", None)
    if scoped_tenant is not None:
        return str(scoped_tenant)
    raise HTTPException(status_code=401, detail="Invalid API key")


def require_role(request: Request, allowed: set[str]) -> None:
    principal = getattr(request.state, "authenticated_key", None)
    role = principal.role if principal is not None else getattr(request.state, "key_role", None)
    if getattr(request.app.state, "store", None) is not None and role not in allowed:
        raise HTTPException(status_code=403, detail="Insufficient key role")
