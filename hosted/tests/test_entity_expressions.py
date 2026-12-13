"""JM-V2-07 expression compiler proof groups."""
import math

import pytest

from jm_hosted.scoring.expressions import ExpressionCompileError, compile_expression


@pytest.mark.parametrize(("definition", "current", "prior", "expected"), [
    ({"type": "identity", "field": "x"}, {"x": .25}, None, .25),
    ({"type": "linear_scale", "field": "x", "min": 0, "max": 10}, {"x": 5}, None, .5),
    ({"type": "log_scale", "field": "x", "base": 10, "floor": 1}, {"x": 10}, None, 1.),
    ({"type": "threshold", "field": "x", "cutoff": 3}, {"x": 3}, None, 1.),
    ({"type": "bucket", "field": "x", "boundaries": [10, 20]}, {"x": 15}, None, .5),
    ({"type": "ratio", "numerator": "a", "denominator": "b"}, {"a": 2, "b": 4}, None, .5),
    ({"type": "delta", "field": "x"}, {"x": .7}, {"x": .2}, .5),
])
def test_expression_golden_vectors(definition: dict, current: dict, prior: dict | None, expected: float) -> None:
    assert compile_expression(definition).evaluate(current, prior) == pytest.approx(expected)


def test_composite_normalizes_weights_and_rejects_cycles() -> None:
    expression = compile_expression({"type": "composite", "children": [
        {"weight": 1, "expression": {"type": "identity", "field": "a"}},
        {"weight": 3, "expression": {"type": "identity", "field": "b"}},
    ]})
    assert expression.evaluate({"a": 0, "b": 1}) == pytest.approx(.75)
    with pytest.raises(ExpressionCompileError, match="cycle"):
        compile_expression("a", {"a": {"type": "composite", "name": "a", "children": ["a"]}})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_non_finite_input_is_rejected(value: float) -> None:
    with pytest.raises(ExpressionCompileError):
        compile_expression({"type": "identity", "field": "x"}).evaluate({"x": value})


def test_invalid_definition_is_rejected_at_compile_time() -> None:
    with pytest.raises(ExpressionCompileError):
        compile_expression({"type": "linear_scale", "field": "x", "min": 2, "max": 2})
    assert math.isfinite(compile_expression({"type": "ratio", "numerator": "a", "denominator": "b"}).evaluate({"a": 1, "b": 0}))
