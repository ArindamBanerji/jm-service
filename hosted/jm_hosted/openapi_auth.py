"""Describe the credentials consumed by JM admission middleware in both API layouts."""
from typing import Any

SWAGGER_OPTIONS = {"persistAuthorization": True, "tryItOutEnabled": True}

_PUBLIC = {"/v1/health", "/v1/auth/register", "/v1/auth/recover", "/v1/auth/recover/confirm"}
_OPERATOR = {"/v1/tenants", "/v1/admin/set-tier", "/v1/admin/logs"}


def document_auth(schema: dict[str, Any]) -> dict[str, Any]:
    info = schema["info"]
    spaces_path = "/jm/v1/spaces" if "/jm/v1/spaces" in schema["paths"] else "/v1/spaces"
    # Keep the first read visible in Swagger's long, lazily rendered operation list.
    tag = "Getting started"
    schema.setdefault("tags", []).insert(0, {"name": tag})
    schema["paths"][spaces_path]["get"]["tags"] = [tag]
    instructions = (
        "Select **Authorize**, paste your workspace API key under **TenantBearer**, and confirm. "
        f"Expand **GET {spaces_path}** and select **Execute** to list your decision spaces. "
        "Swagger sends the `Authorization: Bearer` header for you."
    )
    info["description"] = (info.get("description", "") + "\n\n" + instructions).strip()
    schemes = schema.setdefault("components", {}).setdefault("securitySchemes", {})
    schemes["TenantBearer"] = {
        "type": "http", "scheme": "bearer", "bearerFormat": "API key",
        "description": "Paste your workspace API key. Swagger adds the Bearer prefix to the Authorization header.",
    }
    schemes["OperatorBearer"] = {
        "type": "http", "scheme": "bearer", "description": "Operator credential for service administration.",
    }
    for path, operations in schema["paths"].items():
        route = path.removeprefix("/jm")
        if route in _PUBLIC or not (route.startswith("/v1/") or route == "/health/deep"):
            continue
        if route in {"/v1/billing/events", "/v1/admin/log-drain"}:
            continue  # Paddle signatures and log drain credentials are checked separately.
        scheme = "OperatorBearer" if route in _OPERATOR else "TenantBearer"
        for method, operation in operations.items():
            if method in {"get", "post", "put", "patch", "delete", "head", "options"}:
                operation.setdefault("security", [{scheme: []}])
    return schema
