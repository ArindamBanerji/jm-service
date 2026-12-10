"""Shared PII screening and hosted machine identifier admission."""
import re
from uuid import UUID

from dakshineshwari_common.pii_validator import Violation, validate_fields, validate_no_pii

def valid_machine_id(value: str) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", value):
        return False
    # A generated UUID can contain a nine-digit run by chance. Screen the
    # descriptive prefix independently when the suffix is a canonical UUID.
    prefix, _, suffix = value.rpartition("_")
    try:
        parsed = UUID(suffix)
    except ValueError:
        return not validate_no_pii({"field": value})
    if suffix.lower() in {str(parsed), parsed.hex} and parsed.version == 4:
        return not validate_no_pii({"field": prefix})
    return not validate_no_pii({"field": value})


__all__ = ["Violation", "validate_fields", "validate_no_pii", "valid_machine_id"]
