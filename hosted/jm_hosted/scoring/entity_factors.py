"""Deterministic, bounded compilation and extraction for entity factor maps."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from jm_hosted.entities.relationships import RELATIONS

_PATH = re.compile(r"^state(?:\.[a-z][a-z0-9_]{0,63}){1,8}$")
_DECIMAL = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")


@dataclass(frozen=True)
class CompiledField:
    path: str
    kind: str
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompiledMap:
    fields: dict[str, tuple[CompiledField, ...]]
    mappings: dict[tuple[str, str], dict[str, str]]


def compile_map(definition: dict[str, Any], categories: list[str], factors: list[str]) -> CompiledMap:
    fields: dict[str, tuple[CompiledField, ...]] = {}
    for name, specs in definition.get("fields", {}).items():
        if not isinstance(name, str) or not isinstance(specs, list) or not specs:
            raise HTTPException(422, "invalid factor-map field definition")
        compiled: list[CompiledField] = []
        for spec in specs:
            if not isinstance(spec, dict) or not _PATH.fullmatch(str(spec.get("path", ""))):
                raise HTTPException(422, "invalid factor-map path")
            kind = str(spec.get("kind", ""))
            if kind not in {"number", "boolean", "enum", "number_list"}:
                raise HTTPException(422, "invalid factor-map field kind")
            lo, hi = spec.get("minimum"), spec.get("maximum")
            if kind == "number":
                if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
                    raise HTTPException(422, "numeric fields require bounds")
                if not math.isfinite(float(lo)) or not math.isfinite(float(hi)) or float(lo) >= float(hi):
                    raise HTTPException(422, "invalid numeric bounds")
            compiled.append(CompiledField(str(spec["path"]), kind,
                                          float(lo) if lo is not None else None,
                                          float(hi) if hi is not None else None,
                                          tuple(str(choice) for choice in spec.get("choices", []))))
        fields[name] = tuple(compiled)

    mappings: dict[tuple[str, str], dict[str, str]] = {}
    for mapping in definition.get("mappings", []):
        if not isinstance(mapping, dict):
            raise HTTPException(422, "invalid factor-map mapping")
        category, entity_type = str(mapping.get("category", "")), str(mapping.get("entity_type", ""))
        if category not in categories or not entity_type or (category, entity_type) in mappings:
            raise HTTPException(422, "factor-map mapping is not declared by the space")
        factors_map = mapping.get("factors")
        if not isinstance(factors_map, dict) or set(factors_map) != set(factors):
            raise HTTPException(422, "factor-map axes do not match the space")
        if any(str(value) not in fields for value in factors_map.values()):
            raise HTTPException(422, "factor-map references an undeclared field")
        for name in factors_map.values():
            spec = definition["fields"][name][0]
            if linked := spec.get("linked_entity"):
                relation = RELATIONS.get(linked.get("relationship"))
                if relation is None or spec["kind"] != "number" or len(fields[name]) != 1:
                    raise HTTPException(422, "Invalid linked measurement declaration")
                expected = relation.source if linked["direction"] == "out" else relation.target
                if entity_type != expected:
                    raise HTTPException(422, "Invalid linked mapping endpoint")
        mappings[(category, entity_type)] = {str(k): str(v) for k, v in factors_map.items()}
    return CompiledMap(fields, mappings)


def _walk(state: dict[str, Any], path: str) -> Any:
    current: Any = state
    for part in path.split(".")[1:]:
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _number(value: Any, field: CompiledField) -> float:
    if isinstance(value, bool):
        raise HTTPException(422, "boolean is not a number")
    if isinstance(value, str):
        if not _DECIMAL.fullmatch(value) or len(value) > 32:
            raise HTTPException(422, "invalid numeric value")
        value = float(value)
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise HTTPException(422, "invalid numeric value")
    assert field.minimum is not None and field.maximum is not None
    return min(1.0, max(0.0, (float(value) - field.minimum) / (field.maximum - field.minimum)))


def extract(state: dict[str, Any], entity_type: str, category: str, factors: list[str], compiled: CompiledMap,
            linked: dict[str, list[dict[str, Any]]] | None = None, aggregates: dict[str, str] | None = None) -> tuple[dict[str, float], list[str]]:
    mapping = compiled.mappings.get((category, entity_type))
    if mapping is None:
        raise HTTPException(422, "entity type is not mapped for this category")
    result: dict[str, float] = {}
    defaulted: list[str] = []
    for factor in factors:
        field_name = mapping[factor]
        field = compiled.fields[field_name][0]
        if linked is not None and field_name in linked:
            values = [_walk(peer, field.path) for peer in linked[field_name]]
            if not values or any(v is None for v in values):
                result[factor] = 0.5
                defaulted.append(factor)
                continue
            if field.kind != "number":
                raise HTTPException(422, "Linked extraction requires a numeric field")
            numbers = [_number(v, field) for v in values]
            op = (aggregates or {}).get(field_name, "unique")
            if op == "unique" and len(numbers) != 1:
                raise HTTPException(422, "Ambiguous linked field")
            result[factor] = min(numbers) if op == "min" else max(numbers) if op == "max" else math.fsum(numbers) / len(numbers)
            continue
        value = _walk(state, field.path)
        if value is None:
            result[factor] = 0.5
            defaulted.append(factor)
        elif field.kind == "number":
            result[factor] = _number(value, field)
        elif field.kind == "boolean":
            if not isinstance(value, bool):
                raise HTTPException(422, "boolean fields require booleans")
            result[factor] = 1.0 if value else 0.0
        else:
            raise HTTPException(422, "field kind requires expression mode")
    return result, defaulted
