"""Safe, deterministic compilation of JM entity expressions.

The compiler deliberately accepts data, not Python code.  Compiled expressions
only read the supplied current/prior maps and all results are finite values in
the scorer's unit interval.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from typing import Any, Mapping, Sequence, cast


class ExpressionCompileError(ValueError):
    """Raised when a persisted expression definition is not safe to compile."""


NumberMap = Mapping[str, Any]
_MAX_MAGNITUDE = 1.0e12


def _finite(value: Any, *, name: str = "value") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExpressionCompileError(f"{name} must be numeric")
    number = float(value)
    if not math.isfinite(number) or abs(number) > _MAX_MAGNITUDE:
        raise ExpressionCompileError(f"{name} must be finite and bounded")
    return number


def _bounded(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return min(1.0, max(0.0, value))


def _field(values: NumberMap, path: str) -> Any:
    current: Any = values
    for part in path.split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        else:
            raise ExpressionCompileError(f"missing expression field: {path}")
    return current


def _name(definition: Mapping[str, Any]) -> str | None:
    value = definition.get("name", definition.get("id"))
    return str(value) if value is not None else None


@dataclass(frozen=True)
class CompiledExpression:
    """An immutable expression that can be evaluated without a clock."""

    expression_type: str
    definition: Mapping[str, Any]
    children: tuple[tuple[float, "CompiledExpression"], ...] = ()

    def evaluate(self, current: NumberMap, prior: NumberMap | None = None) -> float:
        """Evaluate against persisted state and optional prior state."""
        kind = self.expression_type
        definition = self.definition
        if kind in {"identity", "passthrough"}:
            return _bounded(_finite(_field(current, _path(definition)), name="identity input"))
        if kind == "linear_scale":
            value = _finite(_field(current, _path(definition)), name="linear input")
            minimum, maximum = _bounds(definition)
            return _bounded((value - minimum) / (maximum - minimum))
        if kind == "log_scale":
            value = max(_finite(_field(current, _path(definition)), name="log input"), self._floor())
            floor = self._floor()
            base = _finite(definition.get("base", 10), name="log base")
            if base <= 1.0:
                raise ExpressionCompileError("log base must be greater than one")
            maximum = definition.get("maximum", definition.get("max"))
            if maximum is None:
                return _bounded(math.log(value / floor, base))
            high = _finite(maximum, name="log maximum")
            if high <= floor:
                raise ExpressionCompileError("log maximum must exceed floor")
            return _bounded(math.log(value / floor) / math.log(high / floor))
        if kind == "threshold":
            value = _finite(_field(current, _path(definition)), name="threshold input")
            cutoff = _finite(definition.get("cutoff"), name="threshold cutoff")
            return 1.0 if value >= cutoff else 0.0
        if kind == "bucket":
            value = _finite(_field(current, _path(definition)), name="bucket input")
            boundaries = tuple(_finite(item, name="bucket boundary") for item in definition["boundaries"])
            index = sum(value >= boundary for boundary in boundaries)
            return _bounded(index / len(boundaries))
        if kind == "ratio":
            numerator = _finite(_field(current, str(definition["numerator"])), name="ratio numerator")
            denominator = _finite(_field(current, str(definition["denominator"])), name="ratio denominator")
            if denominator == 0.0:
                return 0.0
            return _bounded(numerator / denominator)
        if kind == "delta":
            if prior is None:
                raise ExpressionCompileError("delta expressions require a prior map")
            path = _path(definition)
            delta = _finite(_field(current, path), name="delta input") - _finite(_field(prior, path), name="delta prior")
            if "minimum" in definition or "maximum" in definition or "min" in definition or "max" in definition:
                minimum, maximum = _bounds(definition)
                return _bounded((delta - minimum) / (maximum - minimum))
            return _bounded(delta)
        if kind == "composite":
            return _bounded(sum(weight * child.evaluate(current, prior) for weight, child in self.children))
        raise ExpressionCompileError(f"unsupported expression type: {kind}")

    def _floor(self) -> float:
        floor = _finite(self.definition.get("floor", 1.0), name="log floor")
        if floor <= 0.0:
            raise ExpressionCompileError("log floor must be positive")
        return floor

    def to_dict(self) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(json.dumps(self.definition, sort_keys=True, separators=(",", ":"))))


def _path(definition: Mapping[str, Any]) -> str:
    path = definition.get("field", definition.get("path"))
    if not isinstance(path, str) or not path or len(path) > 256:
        raise ExpressionCompileError("expression field must be a non-empty path")
    return path


def _bounds(definition: Mapping[str, Any]) -> tuple[float, float]:
    minimum = _finite(definition.get("minimum", definition.get("min")), name="minimum")
    maximum = _finite(definition.get("maximum", definition.get("max")), name="maximum")
    if maximum <= minimum:
        raise ExpressionCompileError("maximum must exceed minimum")
    return minimum, maximum


def _children(definition: Mapping[str, Any]) -> list[tuple[Mapping[str, Any] | str, float]]:
    raw = definition.get("children", definition.get("expressions", definition.get("components")))
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or not raw:
        raise ExpressionCompileError("composite requires children")
    result: list[tuple[Mapping[str, Any] | str, float]] = []
    explicit_weights = definition.get("weights")
    if explicit_weights is not None and (not isinstance(explicit_weights, Sequence) or len(explicit_weights) != len(raw)):
        raise ExpressionCompileError("composite weights must match children")
    for index, item in enumerate(raw):
        if isinstance(item, Mapping) and "expression" in item:
            child = item["expression"]
            weight = item.get("weight", 1.0)
        else:
            child = item
            weight = explicit_weights[index] if explicit_weights is not None else 1.0
        if not isinstance(child, (Mapping, str)):
            raise ExpressionCompileError("composite child must be an expression object")
        number = _finite(weight, name="composite weight")
        if number < 0.0:
            raise ExpressionCompileError("composite weights cannot be negative")
        result.append((child, number))
    total = sum(weight for _, weight in result)
    if total <= 0.0 or not math.isfinite(total):
        raise ExpressionCompileError("composite weights must have a positive finite sum")
    return [(child, weight / total) for child, weight in result]


class ExpressionCompiler:
    """Compile a named expression registry with cycle detection."""

    def __init__(self, registry: Mapping[str, Mapping[str, Any]] | None = None) -> None:
        self.registry = dict(registry or {})

    def compile(self, definition: Mapping[str, Any] | str) -> CompiledExpression:
        return self._compile(definition, ())

    def _compile(self, definition: Mapping[str, Any] | str, stack: tuple[str, ...]) -> CompiledExpression:
        if isinstance(definition, str):
            if definition not in self.registry:
                raise ExpressionCompileError(f"unknown expression reference: {definition}")
            definition = self.registry[definition]
        if not isinstance(definition, Mapping):
            raise ExpressionCompileError("expression must be an object")
        identity = _name(definition)
        if identity is not None and identity in stack:
            raise ExpressionCompileError("expression cycle detected")
        kind = str(definition.get("type", definition.get("kind", ""))).lower()
        if kind not in {"identity", "passthrough", "linear_scale", "log_scale", "threshold", "bucket", "ratio", "delta", "composite"}:
            raise ExpressionCompileError(f"unsupported expression type: {kind or '<missing>'}")
        next_stack = stack + ((identity,) if identity is not None else ())
        if kind == "linear_scale":
            _path(definition); _bounds(definition)
        elif kind == "log_scale":
            _path(definition); CompiledExpression(kind, definition)._floor()
        elif kind == "threshold":
            _path(definition); _finite(definition.get("cutoff"), name="threshold cutoff")
        elif kind == "bucket":
            _path(definition)
            boundaries = definition.get("boundaries")
            if not isinstance(boundaries, Sequence) or isinstance(boundaries, (str, bytes)) or not boundaries:
                raise ExpressionCompileError("bucket boundaries are required")
            numbers = [_finite(item, name="bucket boundary") for item in boundaries]
            if list(numbers) != sorted(numbers) or len(set(numbers)) != len(numbers):
                raise ExpressionCompileError("bucket boundaries must be strictly ordered")
        elif kind == "ratio":
            if not isinstance(definition.get("numerator"), str) or not isinstance(definition.get("denominator"), str):
                raise ExpressionCompileError("ratio requires numerator and denominator fields")
        elif kind == "delta":
            _path(definition)
            if any(key in definition for key in ("minimum", "maximum", "min", "max")):
                _bounds(definition)
        children: tuple[tuple[float, CompiledExpression], ...] = ()
        if kind == "composite":
            children = tuple((weight, self._compile(child, next_stack)) for child, weight in _children(definition))
        return CompiledExpression(kind, dict(definition), children)


def compile_expression(definition: Mapping[str, Any] | str,
                       registry: Mapping[str, Mapping[str, Any]] | None = None) -> CompiledExpression:
    """Compile one expression using the optional named registry."""
    return ExpressionCompiler(registry).compile(definition)


__all__ = ["CompiledExpression", "ExpressionCompileError", "ExpressionCompiler", "compile_expression"]
