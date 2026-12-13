"""Compile owner rules against deployed relationship and field grants."""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from jm_hosted.entities.relationships import RELATIONS


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    trigger_entity_type: str
    trigger_field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    direction: Literal["in", "out"]
    target_relationship: str
    target_type: str
    target_field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    rule_type: Literal["copy", "increment", "aggregate"]
    overflow: Literal["first_n", "reject_on_overflow"]
    when_equals: str | int | float | bool | None = None
    delta: int | None = Field(default=None, ge=-1000000, le=1000000)
    reducer: Literal["count", "sum", "mean"] | None = None
    empty: int | float | None = None

    @model_validator(mode="before")
    @classmethod
    def unpack_rule_config(cls, value: object) -> object:
        if not isinstance(value, dict) or "rule_config" not in value:
            return value
        data = dict(value)
        options = data.pop("rule_config")
        allowed = {"when_equals", "delta", "reducer", "empty"}
        if not isinstance(options, dict) or set(options) - allowed or data.keys() & options.keys():
            raise ValueError("invalid or duplicate rule_config options")
        return {**data, **options}

    @model_validator(mode="after")
    def validate_definition(self) -> Rule:
        relation = RELATIONS.get(self.target_relationship)
        if relation is None:
            raise ValueError("undeclared relationship")
        ends = (relation.source, relation.target)
        if self.direction == "in":
            ends = ends[::-1]
        if ends != (self.trigger_entity_type, self.target_type):
            raise ValueError("incompatible relationship endpoints")
        if (self.rule_type == "increment") != (self.delta is not None):
            raise ValueError("increment requires a bounded delta")
        if self.rule_type == "aggregate":
            if self.reducer is None or self.empty is None or not isfinite(self.empty):
                raise ValueError("aggregate requires a reducer and finite empty value")
        elif self.reducer is not None or self.empty is not None:
            raise ValueError("unexpected aggregate configuration")
        return self

    def permits(self, fields: Mapping[str, set[str]]) -> bool:
        return self.trigger_field in fields.get(
            self.trigger_entity_type, set()
        ) and self.target_field in fields.get(self.target_type, set())

    def contribution(self, value: object) -> object:
        if self.when_equals is not None and value != self.when_equals:
            return None
        if not isinstance(value, (int, str, float, bool)):
            return None
        if self.rule_type == "increment":
            return self.delta
        if self.reducer == "count":
            return 1
        if self.rule_type == "aggregate" and (type(value) not in (int, float) or not isfinite(float(value))):
            return None
        return value
