"""Agent credential binding and checkpoint integrity primitives."""
from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping, Sequence
from typing import Any


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def checkpoint_mac(
    state: Mapping[str, Any],
    *,
    tenant_id: str,
    space_id: str,
    agent_id: str,
    epoch: int,
    map_revision: int,
    prior_identity: str,
    secret: bytes,
) -> str:
    envelope = {
        "tenant_id": tenant_id, "space_id": space_id, "agent_id": agent_id,
        "epoch": int(epoch), "map_revision": int(map_revision),
        "prior_identity": prior_identity, "state": state,
    }
    key = hmac.new(secret, b"jm-v3-agent-checkpoint:" + tenant_id.encode(), hashlib.sha256).digest()
    return hmac.new(key, canonical(envelope), hashlib.sha256).hexdigest()


def verify_checkpoint(
    state: Mapping[str, Any],
    expected_mac: str,
    *,
    tenant_id: str,
    space_id: str,
    agent_id: str,
    epoch: int,
    map_revision: int,
    prior_identity: str,
    secret: bytes,
) -> None:
    actual = checkpoint_mac(
        state, tenant_id=tenant_id, space_id=space_id, agent_id=agent_id,
        epoch=epoch, map_revision=map_revision, prior_identity=prior_identity,
        secret=secret,
    )
    if not hmac.compare_digest(actual, expected_mac):
        raise ValueError("agent checkpoint integrity failure")


def state_hash(state: Mapping[str, Any] | Sequence[Any]) -> str:
    return hashlib.sha256(canonical(state)).hexdigest()
