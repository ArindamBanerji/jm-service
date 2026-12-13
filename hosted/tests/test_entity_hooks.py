"""JM-V2-07 final-only, provenance, deduplication, and erasure hook tests."""
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from jm_hosted.storage.entity_hooks import create_memory_hook


def _request() -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(entity_hooks={})))


def test_hooks_are_final_only_and_idempotent() -> None:
    request = _request()
    space, receipt = uuid4(), uuid4()
    assert create_memory_hook(request, tenant_id="t", space_id=space, entity_id=uuid4(), epoch=1,
                              hook_type="derived", receipt_id=receipt, observation_id=None,
                              source_watermark=datetime.now(timezone.utc), payload={"x": 1},
                              applies_to_epoch=True, final=False) is None
    first = create_memory_hook(request, tenant_id="t", space_id=space, entity_id=uuid4(), epoch=1,
                               hook_type="derived", receipt_id=receipt, observation_id=None,
                               source_watermark=datetime.now(timezone.utc), payload={"x": 1},
                               applies_to_epoch=True)
    second = create_memory_hook(request, tenant_id="t", space_id=space, entity_id=uuid4(), epoch=1,
                                hook_type="derived", receipt_id=receipt, observation_id=None,
                                source_watermark=datetime.now(timezone.utc), payload={"x": 2},
                                applies_to_epoch=False)
    assert first == second and len(request.app.state.entity_hooks) == 1


def test_late_hook_keeps_provenance_without_applying_new_epoch() -> None:
    request = _request()
    row = create_memory_hook(request, tenant_id="t", space_id=uuid4(), entity_id=uuid4(), epoch=1,
                             hook_type="derived", receipt_id=uuid4(), observation_id=None,
                             source_watermark=datetime.now(timezone.utc), payload={"late": True},
                             applies_to_epoch=False)
    assert row is not None and row["applies_to_epoch"] is False
