"""API key hashing and repository-based principal resolution."""
from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol


class KeyRepository(Protocol):
    async def key_by_hash(self, key_hash: str) -> Mapping[str, Any] | None: ...


@dataclass(frozen=True)
class Principal:
    key_id: str
    tenant_id: str
    role: str


def hash_key(token: str, pepper: str) -> str:
    if not token or not pepper:
        raise ValueError("Missing API key or pepper")
    return hmac.new(pepper.encode(), token.encode(), hashlib.sha256).hexdigest()


async def resolve_principal(authorization: str, pepper: str, repository: KeyRepository) -> Principal | None:
    if not authorization.startswith("Bearer ") or authorization.count(" ") != 1:
        return None
    row = await repository.key_by_hash(hash_key(authorization[7:], pepper))
    if row is None or row.get("revoked_at") is not None:
        return None
    return Principal(key_id=str(row["id"]), tenant_id=str(row["tenant_id"]), role=str(row["role"]))
