"""PII gate coverage with business reference false-positive controls."""
from __future__ import annotations

import pytest

from dakshineshwari_common.pii_validator import validate_no_pii


@pytest.mark.parametrize("value,rule", [
    ("123-45-6789", "ssn"),
    ("4111111111111111", "card"),
    ("378282246310005", "card"),
    ("5555 5555 5555 4444", "card"),
    ("GB29 NWBK 6016 1331 9268 19", "iban"),
    ("DE89 3704 0044 0532 0130 00", "iban"),
    ("Paid from GB29 NWBK 6016 1331 9268 19 today", "iban"),
    ("AB 12 34 56 C", "national_insurance"),
    ("john.doe@example.com", "email"),
    ("+1-555-867-5309", "phone"),
    ("+44 20 7946 0958", "phone"),
    ("Passport No: A12345678", "passport"),
    ("Jane Doe, DOB 01/02/1990", "date_of_birth"),
    ("Jane Doe 1990-02-01", "date_of_birth"),
])
def test_reject_pii(value: str, rule: str) -> None:
    violations = validate_no_pii({"reference": {"reference_tags": [value]}})
    assert rule in {violation.rule for violation in violations}
    assert all(value not in repr(violation) for violation in violations)
    assert all(violation.safe_message == "Sensitive data is not allowed" for violation in violations)


@pytest.mark.parametrize("value", [
    "INV-2026-00847",
    "PO-382716",
    "load-e2e-a1b2c3d4",
    "txn_01m95h1dm6achrgnh6t204prhm",
    "2026-12-06T10:30:00Z",
    "BATCH-1234-RUN-5678",
    "GB29 NWBK 6016 1331 9268 18",  # invalid IBAN check digit
    "4111111111111112",  # invalid Luhn digit
    "passport number",  # context without a number
    "Order Date 2026-12-06",
])
def test_accept_business_references(value: str) -> None:
    assert validate_no_pii({"reference": {"reference_id": value}}) == []


def test_score_route_rejects_iban_and_accepts_invoice(client, headers, created_space, sample_score_input) -> None:
    url = f"/v1/spaces/{created_space}/score"
    sensitive = {**sample_score_input,
                 "reference": {"reference_id": "GB29NWBK60161331926819"}}
    blocked = client.post(url, headers=headers, json=sensitive)
    assert blocked.status_code == 422
    assert "GB29" not in blocked.text

    clean = {**sample_score_input, "reference": {"reference_id": "INV-2026-00847"}}
    accepted = client.post(url, headers=headers, json=clean)
    assert accepted.status_code == 201, accepted.text
