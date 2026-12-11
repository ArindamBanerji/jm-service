"""Tenant-bound authenticated envelopes and signed entity cursors."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

_PREFIX = "jm-entity-v1"


def _key_material(tenant: str, key: str) -> bytes:
    seed = key.encode() if key else b"jm-development-entity-key"
    return base64.urlsafe_b64encode(hmac.digest(seed, b"jm:entity:v1:" + tenant.encode(), "sha256"))


def _keys(tenant: str) -> list[bytes]:
    current = os.environ.get("ZDR_MASTER_KEY", "")
    previous = os.environ.get("ZDR_PREVIOUS_KEYS", "")
    values = [current, *(item.strip() for item in previous.split(",") if item.strip())]
    return [_key_material(tenant, value) for value in values] or [_key_material(tenant, "")]


def seal(value: dict[str, Any], tenant: str, context: str) -> dict[str, str]:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                     allow_nan=False).encode()
    token = Fernet(_keys(tenant)[0]).encrypt(raw).decode()
    return {"alg": _PREFIX, "ctx": hashlib.sha256(context.encode()).hexdigest()[:16], "ct": token}


def open_sealed(value: Any, tenant: str, context: str) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("alg") != _PREFIX:
        return dict(value or {})
    expected = hashlib.sha256(context.encode()).hexdigest()[:16]
    if not hmac.compare_digest(str(value.get("ctx", "")), expected):
        raise ValueError("sealed entity context mismatch")
    token = str(value.get("ct", ""))
    for key in _keys(tenant):
        try:
            decoded = json.loads(Fernet(key).decrypt(token.encode()).decode())
            if not isinstance(decoded, dict):
                raise ValueError("sealed entity payload is not an object")
            return decoded
        except (InvalidToken, ValueError, TypeError, json.JSONDecodeError):
            continue
    raise ValueError("sealed entity payload is unavailable")


def sign_cursor(payload: dict[str, Any], secret: str | None = None) -> str:
    key = (secret or os.environ.get("CURSOR_SIGNING_KEY") or "jm-development-cursor").encode()
    body = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def read_cursor(cursor: str, *, tenant: str, scope: str, secret: str | None = None) -> dict[str, Any]:
    key = (secret or os.environ.get("CURSOR_SIGNING_KEY") or "jm-development-cursor").encode()
    try:
        body, signature = cursor.split(".", 1)
        expected = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        padded = body + "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded).decode())
        if payload.get("tenant") != tenant or payload.get("scope") != scope:
            raise ValueError
        return payload
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise ValueError("invalid cursor") from None
