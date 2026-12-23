"""Stage-tagged failures with bounded diagnostics for authenticated test keys."""
from functools import lru_cache
from http import HTTPStatus
from typing import get_args
from fastapi.routing import APIRoute
from pydantic import BaseModel
from fastapi import HTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from jm_hosted._typing import Request
from jm_hosted.billing.metering import ScoreLimitExceeded
from jm_hosted.score_trace import trace


async def route_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    status = HTTPStatus(exc.status_code)
    extra = exc.detail if isinstance(exc.detail, dict) and exc.detail.get("error") in {
        "tier_required", "entity_limit_reached"} else {}
    return JSONResponse({"stage": "route", "error": status.name.lower(), "detail": exc.detail, **extra},
                        status_code=status.value, headers=exc.headers)


@lru_cache(maxsize=256)
def _body_field_names(model: type[BaseModel]) -> frozenset[str]:
    """Only declared names may be echoed. Dictionary keys can contain private data."""
    names: set[str] = set()
    seen: set[type[BaseModel]] = set()
    pending: list[object] = [model]
    while pending:
        annotation = pending.pop()
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            if annotation in seen:
                continue
            seen.add(annotation)
            for name, field in annotation.model_fields.items():
                names.add(field.alias or name)
                pending.append(field.annotation)
        else:
            pending.extend(get_args(annotation))
    return frozenset(names)


def validation_response(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    names: set[str] = set()
    route = request.scope.get("route")
    if isinstance(route, APIRoute):
        dep = route.dependant
        for param in (*dep.path_params, *dep.header_params, *dep.query_params, *dep.body_params):
            names.add(param.alias or param.name)
        for param in dep.body_params:
            model = param.field_info.annotation
            if isinstance(model, type) and issubclass(model, BaseModel):
                names.update(_body_field_names(model))
    known = {name.lower(): name for name in names}
    body = {"detail": "Invalid request fields", "error": "invalid_request_fields", "stage": "validation"}
    for index, error in enumerate(errors):
        field = next((known[str(part).lower()] for part in reversed(error["loc"])
                      if str(part).lower() in known), "request")
        kind = error["type"]
        trace(f"validation field={field} type={kind}")
        if index == 0 and kind == "sensitive_data":
            body.update(detail=f"Sensitive data is not allowed in {field}", error="sensitive_data", field=field)
            submitted = error.get("input")
            if getattr(request.state, "rate_limit_exempt", False) and isinstance(submitted, str):
                body["prefix"] = submitted[:4]
        if index == 0 and getattr(request.state, "rate_limit_exempt", False):
            body.update(field=field, reason="must be UUID" if kind.startswith("uuid") else kind)
    return JSONResponse(body, status_code=422)


async def database_error(request: Request, exc: Exception) -> JSONResponse:
    state = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if isinstance(exc, PoolTimeout) or state in {"55P03", "40P01", "40001"}:
        return JSONResponse({"stage": "database", "error": "database_busy",
                             "detail": "Database busy, retry the request"}, status_code=503,
                            headers={"Retry-After": "1"})
    if isinstance(exc, DBAPIError) and exc.connection_invalidated:
        return JSONResponse({"stage": "database", "error": "database_unavailable",
                             "detail": "Database connection unavailable"}, status_code=503)
    raise exc


class RateLimited(HTTPException):
    def __init__(self, detail: str, seconds: int = 60):
        super().__init__(429, detail=detail)
        self.seconds = seconds


async def route_limit_response(request: Request, exc: RateLimited) -> JSONResponse:
    return limited(str(exc.detail), "rate_limited", exc.seconds, "route")


def limited(detail: str, code: str, seconds: int, stage: str) -> JSONResponse:
    return JSONResponse({"detail": detail, "stage": stage, "error": code,
                         "retry_after": seconds, "exempt": False}, status_code=429,
                        headers={"Retry-After": str(seconds)})


def score_limit_response(request: Request, exc: ScoreLimitExceeded) -> JSONResponse:
    return JSONResponse(status_code=429, headers={"Retry-After": str(exc.retry_after)}, content=exc.body)
