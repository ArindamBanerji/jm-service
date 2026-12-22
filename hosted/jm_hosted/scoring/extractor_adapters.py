"""Versioned numeric adapter interface. Source provenance stays on the owner envelope."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from fastapi import HTTPException

from jm_hosted.models import Wire
from jm_hosted.scoring.expertise_extraction import FieldValue, Provider

Format = Literal["structured", "transcript", "text"]
Kind = Literal["deterministic", "llm", "webhook"]
Rows = tuple[tuple[FieldValue, ...], ...]


class ExtractorInfo(Wire):
    name: str
    version: str
    kind: Kind
    formats: tuple[Format, ...]
    revision: int = 0
    registration_id: str | None = None


class ExtractorHealth(Wire):
    ok: bool
    latency_ms: float = 0
    error: str | None = None


class ExtractorProtocol(Protocol):
    info: ExtractorInfo
    region: str | None
    retention_days: int | None

    def supports(self, kind: str) -> bool: ...
    async def health(self) -> ExtractorHealth: ...
    async def extract(self, rows: Rows) -> list[tuple[FieldValue, ...]]: ...


@dataclass
class NumericAdapter:
    info: ExtractorInfo
    region: str | None = None
    retention_days: int | None = None
    provider: Provider | None = None

    def supports(self, kind: str) -> bool:
        return kind in self.info.formats

    async def health(self) -> ExtractorHealth:
        return ExtractorHealth(
            ok=self.info.kind == "deterministic" or self.provider is not None
        )

    async def extract(self, rows: Rows) -> list[tuple[FieldValue, ...]]:
        if self.info.kind == "deterministic":
            return list(rows)
        if self.provider is None:
            raise HTTPException(503, "External extractor unavailable")
        return await self.provider.extract(rows)


FORMATS: tuple[Format, ...] = ("structured", "transcript", "text")
BUILTINS = {
    name: NumericAdapter(
        ExtractorInfo(name=name, version="1.0.0", kind="deterministic", formats=formats)
    )
    for name, formats in (
        ("deterministic", FORMATS),
        ("structured_row", ("structured",)),
        ("transcript_turn", ("transcript",)),
    )
}


def scan_adapter(name: str, provider: Provider | None) -> ExtractorProtocol:
    if name == "deterministic-v1":
        return BUILTINS["deterministic"]
    if name in BUILTINS:
        return BUILTINS[name]
    if name == "provider-v1" and provider is not None:
        return NumericAdapter(
            ExtractorInfo(name=name, version="1.0.0", kind="webhook", formats=FORMATS),
            provider.region,
            provider.retention_days,
            provider,
        )
    raise HTTPException(403, "Provider is not approved")
