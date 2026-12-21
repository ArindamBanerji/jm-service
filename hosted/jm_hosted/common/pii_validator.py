"""Shared PII screening and hosted machine identifier admission."""
import re
from uuid import UUID

from dakshineshwari_common.pii_validator import Violation, validate_fields, validate_no_pii

# Screen the descriptive prefix independently of an exact UUIDv4 suffix.
_UUID_SUFFIX = re.compile(r"(?:^|[-_])([0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})$")


def has_sensitive_text(value: str) -> bool:
    match = _UUID_SUFFIX.search(value)
    if match and UUID(match[1]).version == 4:
        value = value[:match.start()]
    return bool(validate_no_pii({"field": value}))


def valid_machine_id(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", value)) and not has_sensitive_text(value)


__all__ = ["Violation", "validate_fields", "validate_no_pii", "valid_machine_id"]
