"""Bounded entity-state validation and JSON Merge Patch helpers."""
from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from typing import Any, cast

from fastapi import HTTPException

_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def canonical_state(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise HTTPException(422, "state must be an object")
    leaves = 0

    def walk(item: Any, depth: int) -> Any:
        nonlocal leaves
        if depth > 8:
            raise HTTPException(422, "state nesting is too deep")
        if isinstance(item, dict):
            out: dict[str, Any] = {}
            for key, child in item.items():
                if not isinstance(key, str) or not _KEY.fullmatch(key):
                    raise HTTPException(422, "state contains an invalid field")
                out[key] = walk(child, depth + 1)
            return out
        if isinstance(item, list):
            if len(item) > 128:
                raise HTTPException(422, "state array is too large")
            return [walk(child, depth + 1) for child in item]
        if isinstance(item, bool) or item is None or isinstance(item, str):
            leaves += 1
            return item
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            if not math.isfinite(float(item)):
                raise HTTPException(422, "state contains a non-finite number")
            leaves += 1
            return item
        raise HTTPException(422, "state contains an unsupported value")

    result = walk(value, 0)
    if leaves > 256:
        raise HTTPException(422, "state contains too many values")
    try:
        encoded = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                             allow_nan=False).encode()
    except (TypeError, ValueError):
        raise HTTPException(422, "state is not valid JSON") from None
    if len(encoded) > 65_536:
        raise HTTPException(413, "state exceeds the maximum size")
    return cast(dict[str, Any], result)


def merge_patch(original: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(original)
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_patch(result[key], value)
        else:
            result[key] = deepcopy(value)
    return canonical_state(result)


def state_digest(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)
