"""Fernet envelopes with authenticated tenant, registration and destination binding."""

import json
import os
from dataclasses import astuple, dataclass

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class CredentialUnavailable(ValueError):
    """Safe public failure for key loading, binding and decryption."""


@dataclass(frozen=True)
class Binding:
    tenant: str
    space: str
    registration: str
    kind: str
    destination: str
    reference: str


def keys() -> MultiFernet:
    primary = os.environ.get("JM_EXTRACTOR_ENCRYPTION_KEY", "")
    if not primary:
        raise CredentialUnavailable("Extractor credential unavailable")
    previous = os.environ.get("JM_PREVIOUS_EXTRACTOR_KEYS", "")
    try:
        return MultiFernet(
            [Fernet(k.strip()) for k in (primary, *filter(None, previous.split(",")))]
        )
    except (ValueError, TypeError):
        raise CredentialUnavailable("Extractor credential unavailable") from None


def encrypt(binding: Binding, value: str) -> bytes:
    return keys().encrypt(json.dumps([astuple(binding), value]).encode())


def decrypt(binding: Binding, ciphertext: bytes) -> str:
    try:
        bound, value = json.loads(keys().decrypt(ciphertext))
        if bound != list(astuple(binding)) or not isinstance(value, str):
            raise ValueError
        return value
    except (InvalidToken, ValueError, TypeError):
        raise CredentialUnavailable("Extractor credential unavailable") from None
