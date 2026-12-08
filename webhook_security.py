"""Outbound webhook encryption, egress validation and exact-byte signing."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import socket
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from dakshineshwari_common.egress import no_egress
from fastapi import HTTPException


class DestinationResolutionError(HTTPException):
    """The destination could not be resolved in this attempt."""


class SigningKeyUnavailable(HTTPException):
    def __init__(self) -> None:
        super().__init__(503, "Webhook signing key unavailable")


def _master(encoded: str) -> bytes:
    try:
        key = base64.b64decode(encoded.encode("ascii"), altchars=b"-_", validate=True)
        if len(key) == 32:
            return key
    except (ValueError, UnicodeError):
        pass
    raise SigningKeyUnavailable()


def _keyring() -> list[bytes]:
    try:
        previous = json.loads(os.getenv("WEBHOOK_ENCRYPTION_PREVIOUS_KEYS", "[]"))
        if not isinstance(previous, list) or not all(isinstance(k, str) for k in previous):
            raise ValueError
        return [_master(value) for value in [os.getenv("WEBHOOK_ENCRYPTION_KEY", ""), *previous]]
    except ValueError:
        raise SigningKeyUnavailable() from None


def _prefix(master: bytes, scope: bytes) -> bytes:
    kid = hashlib.sha256(master).hexdigest()[:32].encode("ascii")
    return b".".join((b"dlj1", kid, scope, b""))


def _cipher(master: bytes, scope: bytes) -> Fernet:
    key = hmac.digest(master, b"DLJ project webhook v1\0" + scope, "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(secret: str, project_id: UUID | None = None) -> bytes:
    master = _master(os.getenv("WEBHOOK_ENCRYPTION_KEY", ""))
    scope = project_id.hex.encode("ascii") if project_id else b"standalone"
    return _prefix(master, scope) + _cipher(master, scope).encrypt(secret.encode())


def decrypt_secret(ciphertext: bytes) -> str:
    keys = _keyring()
    if ciphertext.startswith(b"dlj1."):
        parts = ciphertext.split(b".", 3)
        if len(parts) == 4:
            _, _, scope, token = parts
            for key in keys:
                if ciphertext.startswith(_prefix(key, scope)):
                    try:
                        return _cipher(key, scope).decrypt(token).decode()
                    except (InvalidToken, UnicodeError):
                        break
    else:
        # Older installations stored unversioned Fernet ciphertext.
        for key in keys:
            try:
                return Fernet(base64.urlsafe_b64encode(key)).decrypt(ciphertext).decode()
            except (InvalidToken, UnicodeError):
                continue
    raise SigningKeyUnavailable()


def matches_project(ciphertext: bytes, project_id: UUID) -> bool:
    if not ciphertext.startswith(b"dlj1."):
        return True  # Legacy ciphertext predates project-scoped keys.
    parts = ciphertext.split(b".", 3)
    return len(parts) == 4 and parts[2] == project_id.hex.encode("ascii")


def rewrap_secret(ciphertext: bytes, project_id: UUID) -> bytes:
    if not matches_project(ciphertext, project_id):
        raise SigningKeyUnavailable()
    master = _master(os.getenv("WEBHOOK_ENCRYPTION_KEY", ""))
    if ciphertext.startswith(_prefix(master, project_id.hex.encode("ascii"))):
        return ciphertext
    return encrypt_secret(decrypt_secret(ciphertext), project_id)


def signature(secret: str, timestamp: str, canonical_body: str) -> str:
    payload = timestamp.encode() + b"." + canonical_body.encode("utf-8")
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def _public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.is_global and not any((
        address.is_private, address.is_loopback, address.is_link_local,
        address.is_multicast, address.is_reserved, address.is_unspecified,
    ))


async def validate_public_https(url: str) -> str:
    """Validate syntax and every resolved address immediately before use."""
    if no_egress():
        raise HTTPException(503, "Outbound webhooks disabled")
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise HTTPException(422, 'Invalid webhook URL') from None
    if any(ord(char) < 33 or char == chr(92) for char in url):
        raise HTTPException(422, 'Invalid webhook URL')
    environments = {os.getenv(name, "").strip().lower() for name in (
        "ENVIRONMENT", "RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME")}
    dev_http = (parsed.scheme == "http" and environments.isdisjoint({"production", "prod"})
                and bool(environments & {"development", "dev", "test"})
                and os.getenv("DLJ_WEBHOOK_ALLOW_HTTP") == "1")
    if ((parsed.scheme != "https" and not dev_http) or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment):
        raise HTTPException(422, "Webhook URL must be a public HTTPS URL")
    if len(url) > 2048:
        raise HTTPException(422, "Webhook URL exceeds 2048 characters")
    try:
        standard_port = 80 if dev_http else 443
        port = standard_port if parsed.port is None else parsed.port
        if port != standard_port:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "Webhook URL has an invalid port") from None
    try:
        async with asyncio.timeout(10):
            records = await asyncio.to_thread(
                socket.getaddrinfo, parsed.hostname, port, 0, socket.SOCK_STREAM)
    except (OSError, TimeoutError):
        raise DestinationResolutionError(422, "Webhook hostname could not be resolved") from None
    except UnicodeError:
        raise HTTPException(422, "Invalid webhook hostname") from None
    addresses = {record[4][0].split("%", 1)[0] for record in records}
    if not addresses or any(not _public_address(address) for address in addresses):
        raise HTTPException(422, "Webhook URL must resolve only to public addresses")
    return sorted(addresses)[0]
