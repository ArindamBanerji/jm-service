"""Synchronous HTTP transport with bounded, idempotent retries."""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx

from .errors import (JMAPIError, JMAuthError, JMConflictError, JMConnectionError,
                     JMError, JMForbiddenError, JMNotFoundError, JMQuotaError,
                     JMRateLimitError, JMServerError, JMTimeoutError, JMValidationError)

log = logging.getLogger(__name__)
ERRORS: dict[int, type[JMAPIError]] = {
    401: JMAuthError, 402: JMQuotaError, 403: JMForbiddenError,
    404: JMNotFoundError, 409: JMConflictError, 422: JMValidationError,
}


class _HTTP:
    def __init__(self, api_key: str | None, base_url: str | None,
                 timeout: float, max_retries: int) -> None:
        key = api_key or os.environ.get("JM_API_KEY")
        if not key:
            raise JMError("JM_API_KEY or api_key is required")
        if max_retries < 0:
            raise ValueError("max_retries must be nonnegative")
        self.max_retries = max_retries
        url = base_url or os.environ.get("JM_BASE_URL") or "https://jm.dakshineshwari.net"
        self.client = httpx.Client(base_url=url, timeout=timeout,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json",
                     "Content-Type": "application/json"})

    def request(self, method: str, path: str, *, json: Any = None,
                params: dict[str, Any] | None = None,
                idempotency_key: str | None = None,
                allow_empty: bool = False,
                allow_list: bool = False,
                allow_text: bool = False, retry: bool = True) -> Any:
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        retries = self.max_retries if retry else 0
        for attempt in range(retries + 1):
            try:
                response = self.client.request(method, path, json=json, params=params, headers=headers)
            except httpx.TimeoutException as exc:
                if attempt == retries:
                    raise JMTimeoutError("jm-service request timed out") from exc
                time.sleep(0.5 * 2 ** attempt)
                continue
            except httpx.RequestError as exc:
                if attempt == retries:
                    raise JMConnectionError("jm-service connection failed") from exc
                time.sleep(0.5 * 2 ** attempt)
                continue
            log.debug("jm-service %s %s returned %d", method, path, response.status_code)
            if response.is_success:
                if allow_text:
                    return response.text
                if not response.content:
                    if allow_empty:
                        return {}
                    raise JMError("Empty JSON response")
                try:
                    body = response.json()
                except ValueError as exc:
                    raise JMError("Invalid JSON response") from exc
                if allow_list and isinstance(body, list):
                    return body
                if not isinstance(body, dict):
                    raise JMError("Unexpected JSON response")
                return body
            retry_after = None
            if response.status_code == 429:
                try:
                    retry_after = max(0.0, float(response.headers["Retry-After"]))
                except (KeyError, ValueError):
                    pass
            if response.status_code in (408, 429) or response.status_code >= 500:
                if attempt < retries:
                    time.sleep(retry_after if retry_after is not None else 0.5 * 2 ** attempt)
                    continue
            try:
                error_body = response.json()
            except ValueError:
                error_body = {"detail": response.text}
            if not isinstance(error_body, dict):
                error_body = {"detail": error_body}
            request_id = response.headers.get("X-Request-ID") or error_body.get("request_id")
            if response.status_code == 429:
                raise JMRateLimitError(429, error_body, request_id, retry_after)
            error = ERRORS.get(response.status_code)
            if error is None:
                error = JMServerError if response.status_code >= 500 else JMAPIError
            raise error(response.status_code, error_body, request_id)
        raise AssertionError("Retry loop exhausted")

    def close(self) -> None:
        self.client.close()
