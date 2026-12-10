"""Tenant-bound webhook secret envelopes with legacy Fernet token support."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

_FORMAT = b"jm-hook-v2:"


def configured_keys() -> list[bytes]:
    primary = os.environ.get("HOOK_ENCRYPTION_KEY", "")
    if not primary:
        raise RuntimeError("HOOK_ENCRYPTION_KEY required")
    previous = os.environ.get("JM_PREVIOUS_HOOK_KEYS", "")
    keys = [key.strip().encode() for key in [primary, *(previous.split(",") if previous else [])]]
    for key in keys:
        Fernet(key)
    return keys


def _id(key: bytes) -> bytes:
    return hashlib.sha256(base64.urlsafe_b64decode(key)).hexdigest()[:32].encode()


def _cipher(key: bytes, tenant: str) -> Fernet:
    material = hmac.digest(base64.urlsafe_b64decode(key), b"jm-hook-wrap-v2\0" + tenant.encode(), "sha256")
    return Fernet(base64.urlsafe_b64encode(material))


def wrap(key: bytes, tenant: str, secret: bytes) -> bytes:
    return _FORMAT + _id(key) + b":" + _cipher(key, tenant).encrypt(secret)


def unwrap(keys: list[bytes], tenant: str, ciphertext: bytes) -> bytes:
    if not ciphertext.startswith(_FORMAT):
        return MultiFernet([Fernet(key) for key in keys]).decrypt(ciphertext)
    key_id, _, token = ciphertext[len(_FORMAT):].partition(b":")
    for key in keys:
        if hmac.compare_digest(_id(key), key_id):
            return _cipher(key, tenant).decrypt(token)
    raise InvalidToken


def rewrap(keys: list[bytes], tenant: str, ciphertext: bytes) -> bytes:
    plaintext = unwrap(keys, tenant, ciphertext)
    if ciphertext.startswith(_FORMAT + _id(keys[0]) + b":"):
        return ciphertext
    return wrap(keys[0], tenant, plaintext)
