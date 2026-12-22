"""Bounded, data-only adapters. Subject bindings always come from the owner envelope."""

from __future__ import annotations

import re
from dataclasses import dataclass
from math import isfinite
from typing import Annotated, Any, Literal, Protocol
from uuid import UUID

from fastapi import HTTPException
from pydantic import BeforeValidator, Field
from jm_hosted.contracts import Name
from jm_hosted.models import Wire, Unit, Space
from jm_hosted.scoring.expertise_geometry import geometry_version

SourceKind = Literal["meeting", "case_note", "email"]
Adapter = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class Binding(Wire):
    entity_id: UUID | None = None
    category: Name


class Row(Binding):
    values: dict[str, Any]


class Turn(Binding):
    speaker: str | None = None
    text: str


MAX_UNITS = 100
MAX_BYTES = 256 * 1024


def bounded_units(value: Any) -> Any:
    if isinstance(value, list) and len(value) > MAX_UNITS:
        raise HTTPException(413, "Maximum 100 source units")
    return value


class Structured(Wire):
    kind: Literal["structured"]
    rows: Annotated[list[Row], BeforeValidator(bounded_units)]


class Transcript(Wire):
    kind: Literal["transcript"]
    turns: Annotated[list[Turn], BeforeValidator(bounded_units)]


class Document(Turn):
    kind: Literal["text"]


class ScanInput(Wire):
    source_ref: UUID
    source_version: int = Field(strict=True, ge=1)
    source_kind: SourceKind
    extractor: Adapter = "deterministic-v1"
    input: Annotated[Structured | Transcript | Document, Field(discriminator="kind")]


class Bundle(Wire):
    """Deployment-approved calibration for a particular geometry and extractor."""

    tenant: str
    space_id: UUID
    scorer_revision: int
    engine: str
    prototypes_per_category: int
    categories: list[str]
    actions: list[str]
    factors: list[str]
    source_kind: SourceKind
    formats: list[Literal["structured", "transcript", "text"]]
    extractor: Adapter
    version: str = Field(min_length=1)
    radius: dict[str, Annotated[float, Field(ge=0, allow_inf_nan=False)]]
    confidence: dict[Literal["ratio", "percent", "mixed"], Unit]
    aliases: dict[str, list[str]] = Field(default_factory=dict)
    registration_id: UUID | None = None
    registration_revision: int | None = None
    provider_region: str | None = None
    provider_retention_days: Literal[0] | None = None

    def calibration_record(self) -> dict[str, Any]:
        # Keep fingerprints already sealed by deterministic and provider-v1 scans.
        omit = {key for key in ("registration_id", "registration_revision") if getattr(self, key) is None}
        return self.model_dump(mode="json", exclude=omit)

    def compatible(self, tenant: str, space: Space, source: ScanInput) -> bool:
        return self.matches(
            tenant, space, source.source_kind, source.input.kind, source.extractor
        )

    def matches(
        self, tenant: str, space: Space, kind: str, fmt: str, adapter: str
    ) -> bool:
        g = geometry_version(space, tenant, "")
        return (
            self.tenant == tenant
            and self.space_id == space.id
            and self.scorer_revision == g.revision
            and self.engine == g.engine
            and self.prototypes_per_category == g.prototypes_per_category
            and (tuple(self.categories), tuple(self.actions), tuple(self.factors))
            == g.axes
            and self.source_kind == kind
            and fmt in self.formats
            and self.extractor == adapter
        )


@dataclass(frozen=True)
class FieldValue:
    name: str
    value: float
    unit: Literal["ratio", "percent"]


@dataclass(frozen=True)
class UnitInput:
    binding: Binding
    fields: tuple[FieldValue, ...]
    reason: str | None
    confidence_cap: float = 1.0
    uniform_values: bool = False


class Provider(Protocol):
    """Only allowlisted numeric evidence crosses the adapter boundary."""

    region: str
    retention_days: int

    async def extract(
        self, rows: tuple[tuple[FieldValue, ...], ...]
    ) -> list[tuple[FieldValue, ...]]: ...


_LABEL = re.compile(
    r"([\w -]{1,64})\s*[:=]\s*([^\s;]+)\s*(ratio|percent|%)", re.IGNORECASE
)
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


def split_units(source: ScanInput) -> list[Row | Turn]:
    value = source.input
    if isinstance(value, Structured):
        units: list[Row | Turn] = list(value.rows)
    elif isinstance(value, Transcript):
        units = list(value.turns)
    else:
        units = []
        for line in value.text.splitlines():
            if line.strip():
                if len(units) >= MAX_UNITS:
                    raise HTTPException(413, "Maximum 100 source units")
                units.append(
                    Turn(entity_id=value.entity_id, category=value.category, text=line)
                )
    if len(units) > MAX_UNITS:
        raise HTTPException(413, "Maximum 100 source units")
    if not units:
        raise HTTPException(422, "Source has no units")
    return units


def evidence(unit: Row | Turn, names: set[str]) -> UnitInput:
    binding = Binding(entity_id=unit.entity_id, category=unit.category)
    fields: list[FieldValue] = []
    if isinstance(unit, Row):
        for name, data in unit.values.items():
            if (
                not isinstance(data, dict)
                or set(data) != {"value", "unit"}
                or type(data["value"]) not in (float, int)
                or data["unit"] not in ("ratio", "percent")
            ):
                return UnitInput(binding, (), "invalid_factors")
            try:
                value = float(data["value"])
            except OverflowError:
                return UnitInput(binding, (), "invalid_factors")
            fields.append(FieldValue(name.casefold(), value, data["unit"]))
    else:
        for clause in unit.text.split(";"):
            match = _LABEL.fullmatch(clause.strip())
            if not match:
                if "=" in clause or ":" in clause:
                    return UnitInput(binding, (), "invalid_factors")
                continue
            label, number, scale = match.groups()
            if not _NUMBER.fullmatch(number):
                return UnitInput(binding, (), "invalid_factors")
            fields.append(
                FieldValue(
                    label.strip().casefold(),
                    float(number),
                    "ratio" if scale.lower() == "ratio" else "percent",
                )
            )
    if not 1 <= len(fields) <= 64 or any(
        f.name not in names or not isfinite(f.value) for f in fields
    ):
        return UnitInput(binding, (), "invalid_factors")
    return UnitInput(binding, tuple(fields), None)


def normalize(
    unit: UnitInput, factors: list[str], aliases: dict[str, list[str]]
) -> tuple[dict[str, float], str]:
    values: dict[str, float] = {}
    units = set()
    for field in unit.fields:
        targets = {name for name in factors if name.casefold() == field.name}
        targets.update(aliases.get(field.name, []))
        if len(targets) != 1:
            return {}, "ambiguous_alias"
        name = targets.pop()
        amount = field.value / 100 if field.unit == "percent" else field.value
        if (
            name not in factors
            or name in values
            or not isfinite(amount)
            or not 0 <= amount <= 1
        ):
            return {}, "invalid_factors"
        values[name] = amount
        units.add(field.unit)
    if set(values) != set(factors):
        return {}, "invalid_factors"
    return values, units.pop() if len(units) == 1 else "mixed"
