"""Detect common PII patterns without retaining or echoing matched data."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date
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
_PHONE = re.compile(r"(?<![\w.])(?:\(?\d{3}\)?[ .()\-]+\d{3}[ .()\-]+\d{4}|\d{10})(?![\w.])")
_INTL_PHONE = re.compile(r"(?<![\w.])\+[1-9]\d{0,2}(?:[ .()\-]*\d){7,14}(?![\w.])")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}(?![A-Za-z0-9])", re.I)
_NINO = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D](?![A-Za-z0-9])", re.I)
_PASSPORT = re.compile(r"\b(?:U\.?S\.?\s+)?passport\s*(?:number|no\.?|#)?\s*[:#-]?\s*([A-Z0-9]{6,9})\b", re.I)
_PASSPORT_NEW = re.compile(r"(?<![A-Za-z0-9])[A-Z]\d{8}(?![A-Za-z0-9])", re.I)
_PERSON_NAME = re.compile(r"\b[A-Z][a-z]{1,30}\s+[A-Z][a-z]{1,30}\b")
_BIRTH_DATE = re.compile(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?![\dT])|(?<!\d)(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?!\d)")
_BUSINESS_PAIRS = {"Order Date", "Invoice Date", "Purchase Order", "Batch Run", "Transaction Date"}
_KNOWN_IBAN_LENGTHS = {"GB": 22, "DE": 22}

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


def _card_number(digits: str) -> bool:
    length = len(digits)
    visa = digits.startswith("4") and length in {13, 16, 19}
    mastercard = length == 16 and (51 <= int(digits[:2]) <= 55 or 2221 <= int(digits[:4]) <= 2720)
    amex = length == 15 and digits[:2] in {"34", "37"}
    return (visa or mastercard or amex) and _luhn(digits)


def _iban_number(candidate: str) -> bool:
    compact = ""
    for group in candidate.upper().split():
        compact += group
        if not 15 <= len(compact) <= 34:
            continue
        expected = _KNOWN_IBAN_LENGTHS.get(compact[:2])
        if expected is not None and len(compact) != expected:
            continue
        rearranged = compact[4:] + compact[:4]
        remainder = 0
        for char in rearranged:
            for digit in str(ord(char) - 55) if char.isalpha() else char:
                remainder = (remainder * 10 + int(digit)) % 97
        if remainder == 1:
            return True
    return False


def _birth_date_with_name(value: str) -> bool:
    names = [match.group() for match in _PERSON_NAME.finditer(value)]
    if not names or all(name in _BUSINESS_PAIRS for name in names):
        return False
    for match in _BIRTH_DATE.finditer(value):
        parts = match.groups()
        if parts[0] is not None:
            year, month, day = map(int, parts[:3])
            candidates = [(year, month, day)]
        else:
            first, second, year = map(int, parts[3:])
            candidates = [(year, first, second), (year, second, first)]
        for year, month, day in candidates:
            try:
                if year <= date.today().year and year >= date.today().year - 125:
                    date(year, month, day)
                    return True
            except ValueError:
                continue
    return False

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
            if _PHONE.search(normalized) or any(
                10 <= len(re.sub(r"\D", "", match.group())) <= 15
                for match in _INTL_PHONE.finditer(normalized)
            ): rules.append("phone")
            if any(_card_number(re.sub(r"\D", "", match.group())) for match in _CARD.finditer(normalized)):
                rules.append("card")
            if any(_iban_number(match.group()) for match in _IBAN.finditer(normalized)):
                rules.append("iban")
            if _NINO.search(normalized): rules.append("national_insurance")
            if any(any(char.isdigit() for char in match.group(1))
                   for match in _PASSPORT.finditer(normalized)) or _PASSPORT_NEW.search(normalized):
                rules.append("passport")
            if _birth_date_with_name(normalized): rules.append("date_of_birth")
            if compact != normalized and _EMAIL.search(compact): rules.append("email")
            for rule in dict.fromkeys(rules):
                violations.append(Violation(path, rule, "Sensitive data is not allowed"))
    visit(data, schema_path)
    return violations


def validate_no_pii(data: Mapping[str, Any], schema_path: str = "") -> list[Violation]:
    """Return safe violations for caller-owned schema fields."""
    return validate_fields(data, schema_path)
