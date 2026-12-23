"""Focused tests for deterministic category modality detection."""
import numpy as np
import pytest
from uuid import uuid4

from jm_hosted.mode_detection import detect_modes, should_switch


def _rows(values, category="c"):
    return [{"category": category, "factors": [float(value), float(value) * .5]} for value in values]


def test_unimodal_returns_one():
    assert detect_modes(_rows(np.linspace(.2, .3, 40)), "c") == 1


def test_four_clusters_are_detected():
    values = np.concatenate([np.full(10, value) for value in (.05, .35, .65, .95)])
    assert detect_modes(_rows(values), "c") >= 4


def test_should_switch_thresholds():
    assert not should_switch(.8, 4)
    assert not should_switch(.7, 3)
    assert should_switch(.79, 4)


def test_insufficient_data_is_unimodal():
    assert detect_modes(_rows(range(19)), "c") == 1


def test_category_filter():
    assert detect_modes(_rows(np.r_[np.zeros(10), np.ones(10)]), "other") == 1


def test_one_dimensional_factors():
    assert detect_modes(_rows(np.r_[np.zeros(10), np.ones(10)]), "c") == 2


def test_identical_vectors_are_safe():
    assert detect_modes(_rows(np.ones(40)), "c") == 1


def test_deterministic():
    rows = _rows(np.r_[np.zeros(10), np.ones(10), np.full(10, 2)])
    assert detect_modes(rows, "c") == detect_modes(rows, "c")


@pytest.mark.parametrize("accuracy,modes,expected", [(.81, 4, False), (.2, 1, False), (.2, 4, True)])
def test_switch_matrix(accuracy, modes, expected):
    assert should_switch(accuracy, modes) is expected


@pytest.mark.parametrize("bad", [0, -1, 1.5])
def test_invalid_modes_rejected(bad):
    with pytest.raises(ValueError):
        should_switch(.5, bad)


def test_missing_factors_are_ignored():
    assert detect_modes([{"category": "c", "factors": None}] * 30, "c") == 1


def test_nonfinite_factors_are_ignored():
    assert detect_modes(_rows([np.nan] * 30), "c") == 1


def test_other_categories_do_not_change_result():
    rows = _rows(np.linspace(.2, .3, 40)) + _rows(np.r_[np.zeros(10), np.ones(10)], "other")
    assert detect_modes(rows, "c") == 1


def test_cluster_limit_is_bounded():
    values = np.concatenate([np.full(10, value) for value in np.linspace(0, 1, 10)])
    assert detect_modes(_rows(values), "c") <= 8


def test_invalid_minimum_rejected():
    with pytest.raises(ValueError):
        detect_modes(_rows(range(20)), "c", 1)


def test_modality_endpoint_and_category_switch(client, headers):
    created = client.post("/v1/spaces", headers=headers, json={
        "name": "modality", "oracle_policy": "fixture", "categories": ["c", "other"],
        "actions": ["approve", "review"], "factors": ["x", "y"]})
    assert created.status_code == 201, created.text
    space = created.json()["id"]
    report = client.get(f"/v1/spaces/{space}/categories/modality", headers=headers)
    assert report.status_code == 200 and len(report.json()["categories"]) == 2
    for index in range(4):
        seeded = client.post(f"/v1/spaces/{space}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                             json={"category": "c", "reference": {"reference_id": f"seed-{index}"},
                                   "factors": {"x": .2, "y": .8}})
        assert seeded.status_code == 201
    switched = client.post(f"/v1/spaces/{space}/categories/c/scorer", headers=headers,
                           json={"scorer": "glvq", "prototypes": 4})
    assert switched.status_code == 200, switched.text
    assert switched.json()["scorer"] == "glvq"
    scored = client.post(f"/v1/spaces/{space}/score", headers={**headers, "Idempotency-Key": str(uuid4())},
                         json={"category": "c", "reference": {"reference_id": "case"}, "factors": {"x": .2, "y": .8}})
    assert scored.status_code == 201, scored.text


def test_category_switch_requires_owner(client, headers):
    created = client.post("/v1/spaces", headers=headers, json={
        "name": "modality-auth", "oracle_policy": "fixture", "categories": ["c"],
        "actions": ["approve", "review"], "factors": ["x", "y"]})
    assert created.status_code == 201
    response = client.post(f"/v1/spaces/{created.json()['id']}/categories/c/scorer",
                           headers={"Authorization": "Bearer invalid"}, json={"scorer": "glvq"})
    assert response.status_code in {401, 403}
