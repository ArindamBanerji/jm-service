"""Detect common PII patterns without retaining or echoing matched data."""
from __future__ import annotations
from dataclasses import dataclass
import re
import unicodedata
from collections.abc import Mapping
from typing import Any

@dataclass(frozen=True)
class Violation:
    field: str
    rule: str
    safe_message: str

_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w.-])", re.I)
_SSN = re.compile(r"(?<!\d)(?:\d{3}[- ]\d{2}[- ]\d{4}|\d{9})(?!\d)")
_PHONE = re.compile(r"(?<![\w.])\+?\d?[ .()\-]*(?:\(?\d{3}\)?[ .()\-]*)\d{3}[ .()\-]*\d{4}(?![\w.])")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")

def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0

def validate_fields(data: Mapping[str, Any], schema_path: str = "") -> list[Violation]:
    violations: list[Violation] = []
    def visit(value: Any, path: str) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                # Paths use supplied names only for permitted schema fields.
                segment = key if key in {"reference", "reference_id", "reference_tags", "name", "categories", "actions", "factors"} else "field"
                visit(child, f"{path}.{segment}" if path else segment)
        elif isinstance(value, (list, tuple)):
            for index, child in enumerate(value):
                visit(child, f"{path}[{index}]")
        elif isinstance(value, str):
            normalized = unicodedata.normalize("NFKC", value)
            compact = re.sub(r"[\s()\-.]", "", normalized)
            rules = []
            if _EMAIL.search(normalized): rules.append("email")
            if _SSN.search(normalized): rules.append("ssn")
            if _PHONE.search(normalized): rules.append("phone")
            if any(_luhn(re.sub(r"\D", "", match.group())) for match in _CARD.finditer(normalized)):
                rules.append("card")
            if compact != normalized and _EMAIL.search(compact): rules.append("email")
            for rule in dict.fromkeys(rules):
                violations.append(Violation(path, rule, "Sensitive data is not allowed"))
    visit(data, schema_path)
    return violations


def validate_no_pii(data: Mapping[str, Any], schema_path: str = "") -> list[Violation]:
    """Return safe violations for caller-owned schema fields."""
    return validate_fields(data, schema_path)
