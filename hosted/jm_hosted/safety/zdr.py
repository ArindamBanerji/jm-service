"""Versioned tenant-keyed commitments to canonical score inputs."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import struct
from collections.abc import Mapping, Sequence
from uuid import UUID

from jm_hosted.models import ScoreIn, SpaceCreate


def _pack_string(value: str) -> bytes:
    raw = value.encode("utf-8")
    return len(raw).to_bytes(4, "big") + raw


def canonical_score(score_in: ScoreIn, factor_order: Sequence[str]) -> bytes:
    """Use the registered axis order and exact finite IEEE-754 float64 bits."""
    if score_in.factors is None:
        raise ValueError("Factors are required for a commitment")
    if set(score_in.factors) != set(factor_order) or len(score_in.factors) != len(factor_order):
        raise ValueError("Factor names differ from the space schema")
    prefix = [_pack_string(score_in.reference.reference_id),
              _pack_string(json.dumps(score_in.reference.reference_tags, separators=(",", ":"))),
              _pack_string(score_in.category)]
    if score_in.entity_id is not None:
        prefix.append(_pack_string(str(score_in.entity_id)))
    for name in factor_order:
        value = score_in.factors[name]
        if isinstance(value, bool) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Factors must be finite normalized numbers")
        prefix.append(_pack_string(name))
        prefix.append(struct.pack("!d", value))
    return b"".join(prefix)


def compute_commitment(tenant_id: str, space_id: UUID | str, request_key: UUID | str,
                       score_in: ScoreIn, key_version: int, *, tenant_secret: bytes,
                       factor_order: Sequence[str]) -> str:
    if key_version < 1 or not tenant_secret:
        raise ValueError("Invalid commitment key")
    key = hmac.new(tenant_secret, b"jm:zdr:v" + str(key_version).encode() + b":" + tenant_id.encode(), hashlib.sha256).digest()
    message = b"jm-score\0" + b"".join(_pack_string(str(x)) for x in (tenant_id, space_id, request_key))
    message += canonical_score(score_in, factor_order)
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_commitment(stored_commitment: str, tenant_id: str, space_id: UUID | str,
                      request_key: UUID | str, score_in: ScoreIn, key_version: int,
                      *, tenant_secret: bytes, factor_order: Sequence[str]) -> bool:
    expected = compute_commitment(tenant_id, space_id, request_key, score_in, key_version,
                                  tenant_secret=tenant_secret, factor_order=factor_order)
    return hmac.compare_digest(stored_commitment, expected)
