"""Timestamp semantics at the evidence boundary, before database validation."""
from datetime import datetime, timezone
from itertools import product
import json
from unittest.mock import Mock
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from jm_hosted.models import VerifyIn
from jm_hosted.scoring.evidence import resolve_evidence
from jm_hosted.scoring.oracle import Decision


@pytest.mark.parametrize("suffix", ["Z", "+00:00", "-08:00"])
def test_resolve_evidence_roundtrip(suffix: str) -> None:
    decision = Mock(spec=Decision, tenant="test", receipt_id=uuid4(), reference_id="case")
    request = Mock()
    request.app.state.settings.jm_env = "production"
    payload = VerifyIn.model_validate_json(json.dumps({
        "receipt_id": str(decision.receipt_id), "executed_action": "review",
        "observed_at": "2024-04-08T09:30:00" + suffix, "evidence_id": "event",
    }))
    evidence, source = resolve_evidence(request, decision, "test", payload, "reported")
    assert source == "reported"
    assert evidence.observed_at == payload.observed_at
    assert evidence.observed_at.utcoffset() is not None


def test_datetime_comparison_types() -> None:
    naive = datetime(2024, 1, 1, 12)
    values = (naive.replace(tzinfo=timezone.utc), naive.replace(tzinfo=ZoneInfo("UTC")), naive)
    for left, right in product(values, repeat=2):
        if (left.tzinfo is None) != (right.tzinfo is None):
            assert left != right
            with pytest.raises(TypeError):
                _ = left <= right
        else:
            assert left == right and left <= right and left >= right
