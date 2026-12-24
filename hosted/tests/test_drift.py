from __future__ import annotations

from math import isfinite
from uuid import UUID

import pytest

from jm_hosted.drift import DriftDetector, population_stability_index
from tests.p2_helpers import score_case, verify_case


pytestmark = pytest.mark.usefixtures("paid_memory_tenants")


def test_update_accumulates_outcomes() -> None:
    detector = DriftDetector(window_size=3)
    detector.update(0.2, "claims", "a")
    detector.update(0.8, "claims", "b")
    assert [r.outcome for r in detector.get_window()] == [0.2, 0.8]


def test_stable_accuracy_has_no_alert() -> None:
    detector = DriftDetector(window_size=5)
    for _ in range(10):
        detector.update(1.0, "claims")
    report = detector.check()
    assert report.alert is False
    assert report.accuracy_delta == pytest.approx(0.0)


def test_accuracy_drop_alerts() -> None:
    detector = DriftDetector(window_size=10)
    for _ in range(10):
        detector.update(1.0, "claims")
    for _ in range(10):
        detector.update(0.0, "claims")
    report = detector.check()
    assert report.accuracy_delta == pytest.approx(-1.0)
    assert report.alert is True


def test_psi_detects_distribution_shift_without_accuracy_drop() -> None:
    detector = DriftDetector(window_size=100)
    for index in range(100):
        detector.update(0.0 if index % 2 == 0 else 1.0, "claims")
    for _ in range(100):
        detector.update(0.5, "claims")
    report = detector.check()
    assert report.accuracy_delta == pytest.approx(0.0)
    assert report.psi > 0.25
    assert report.alert is True


def test_by_category_breakdown() -> None:
    detector = DriftDetector(window_size=4)
    for category, value in (("a", 1.0), ("b", 0.0), ("a", 1.0), ("b", 0.0)):
        detector.update(value, category)
    for category, value in (("a", 0.0), ("b", 0.0), ("a", 0.0), ("b", 0.0)):
        detector.update(value, category)
    assert set(detector.check().by_category) == {"a", "b"}
    assert detector.check().by_category["a"].accuracy_delta == pytest.approx(-1.0)


def test_window_rolls_oldest_items_off() -> None:
    detector = DriftDetector(window_size=3)
    for value in (1.0, 0.0, 1.0, 0.0):
        detector.update(value, "claims")
    assert [r.outcome for r in detector.get_window()] == [0.0, 1.0, 0.0]


def test_identical_distributions_have_zero_psi() -> None:
    detector = DriftDetector(window_size=2)
    rows = detector.get_window()
    assert population_stability_index(rows, rows) == 0.0
    detector.update(0.1, "claims")
    detector.update(0.9, "claims")
    assert population_stability_index(detector.get_window(), detector.get_window()) == pytest.approx(0.0)


def test_shifted_distribution_has_high_psi() -> None:
    first = DriftDetector(window_size=100)
    for index in range(100):
        first.update(0.0 if index % 2 == 0 else 1.0, "claims")
    baseline = first.get_window()
    current = [type(baseline[0])(0.5, "claims") for _ in range(100)]
    assert population_stability_index(current, baseline) > 0.25


def test_psi_laplace_smoothing_is_finite_with_zero_bins() -> None:
    detector = DriftDetector(window_size=10)
    for _ in range(20):
        detector.update(0.0, "claims")
    report = detector.check()
    assert isfinite(report.psi)


def test_verify_updates_drift_report(client, headers, created_space, sample_score_input) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    _, result = verify_case(client, created_space, headers, sample_score_input, score)
    assert result["verdict"] == "CONFIRM"
    detector = client.app.state.drift_detectors[("tenant-a", UUID(created_space))]
    assert detector.get_window()[0].outcome == 1.0


def test_drift_endpoint_returns_report(client, headers, created_space) -> None:
    response = client.get(f"/v1/spaces/{created_space}/drift", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["overall_accuracy"] == 0.0
    assert body["alert"] is False
    assert body["by_category"] == {}


def test_drift_history_returns_trend(client, headers, created_space, sample_score_input) -> None:
    score = score_case(client, created_space, headers, sample_score_input)
    verify_case(client, created_space, headers, sample_score_input, score)
    response = client.get(f"/v1/spaces/{created_space}/drift/history?window=5", headers=headers)
    assert response.status_code == 200
    assert len(response.json()["history"]) == 1


def test_empty_detector_is_zeroed() -> None:
    report = DriftDetector().check()
    assert report.overall_accuracy == 0.0
    assert report.baseline_accuracy == 0.0
    assert report.psi == 0.0
    assert report.by_entity == {}


def test_unknown_entity_is_not_in_report() -> None:
    detector = DriftDetector(window_size=2)
    detector.update(1.0, "claims")
    assert detector.check().by_entity == {}


def test_invalid_outcome_rejected() -> None:
    detector = DriftDetector()
    with pytest.raises(ValueError):
        detector.update(float("nan"), "claims")


def test_category_present_only_on_one_side_is_safe() -> None:
    detector = DriftDetector(window_size=2)
    detector.update(1.0, "old")
    detector.update(1.0, "old")
    detector.update(0.0, "new")
    detector.update(0.0, "new")
    report = detector.check()
    assert set(report.by_category) == {"old", "new"}
    assert all(isfinite(item.psi) for item in report.by_category.values())
    assert all(not item.alert and item.accuracy_delta == 0 for item in report.by_category.values())


def test_history_limit_zero_is_empty_and_constructor_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        DriftDetector(window_size=0)
    assert DriftDetector().history(0) == []


def test_restart_restores_recent_fractional_outcomes_for_each_space(db_client, monkeypatch) -> None:
    import json
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from jm_hosted.drift import restore_from_store
    from tests.p3_helpers import space, tenant
    from tests.test_signed_evidence import _body, _claims

    scopes = []
    signing_key = Ed25519PrivateKey.generate()
    for _ in range(2):
        tenant_id, auth_headers = tenant(db_client)
        space_id = space(db_client, auth_headers)
        scopes.append((tenant_id, UUID(space_id)))
        monkeypatch.setenv("JM_EVIDENCE_PUBLIC_KEYS", json.dumps({
            tenant_id: {"fixture": {"v1": signing_key.public_key().public_bytes_raw().hex()}}
        }))
        for quality in (.1, .4, .7):
            receipt = score_case(db_client, space_id, auth_headers, {
                "reference": {"reference_id": "quality_case"}, "category": "routine", "factors": {"age": .5}
            })
            claims = _claims(tenant_id, space_id, receipt, "quality_case", "fixture")
            claims.update(outcome_quality=quality, outcome_schema="quality_v1")
            response = db_client.post(f"/v1/spaces/{space_id}/verify", headers=auth_headers,
                                      json={**_body(signing_key, claims), "outcome_quality": quality})
            assert response.status_code == 200, response.text

    restored: dict = {}
    db_client.portal.call(restore_from_store, db_client.app.state.store, restored, 2)
    for scope in scopes:
        assert [r.outcome for r in restored[scope].get_window()] == [.4, .7]
