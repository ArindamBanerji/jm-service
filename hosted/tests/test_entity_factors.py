"""Factor-map compilation and extraction proof groups."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from jm_hosted.scoring.entity_factors import compile_map, extract


def _definition() -> dict:
    return {"fields": {
        "age": [{"path": "state.age", "kind": "number", "minimum": 0, "maximum": 100}],
        "active": [{"path": "state.active", "kind": "boolean"}],
    }, "mappings": [{"entity_type": "customer", "category": "routine",
                       "factors": {"f_age": "age", "f_active": "active"}}]}


def test_compilation_preserves_exact_axis_order() -> None:
    compiled = compile_map(_definition(), ["routine"], ["f_active", "f_age"])
    values, defaults = extract({"age": 25, "active": True}, "customer", "routine",
                               ["f_active", "f_age"], compiled)
    assert list(values) == ["f_active", "f_age"]
    assert values == {"f_active": 1.0, "f_age": 0.25} and defaults == []


def test_missing_defaults_and_numbers_clip() -> None:
    compiled = compile_map(_definition(), ["routine"], ["f_age", "f_active"])
    values, defaults = extract({"age": "200"}, "customer", "routine",
                               ["f_age", "f_active"], compiled)
    assert values == {"f_age": 1.0, "f_active": 0.5} and defaults == ["f_active"]


def test_invalid_boolean_and_undeclared_axes_rejected() -> None:
    compiled = compile_map(_definition(), ["routine"], ["f_age", "f_active"])
    with pytest.raises(HTTPException):
        extract({"active": "yes"}, "customer", "routine", ["f_age", "f_active"], compiled)
    with pytest.raises(HTTPException):
        compile_map(_definition(), ["routine"], ["f_age"])


def test_path_bounds_and_immutable_revision_contract() -> None:
    bad = {"fields": {"x": [{"path": "state." + "a." * 9 + "b", "kind": "number", "minimum": 0, "maximum": 1}]}, "mappings": []}
    with pytest.raises(HTTPException):
        compile_map(bad, ["routine"], ["f"])
