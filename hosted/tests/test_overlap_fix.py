"""Ordinary spaces coexist with half-open, date-routed policies."""
import pytest

from tests.test_policy_routing import BASE, CUT, OLD, api, config, create, route, score  # noqa: F401


def test_three_undated(api):
    assert len({create(api, name)["id"] for name in ("claims", "accounts", "treasury")}) == 3


@pytest.mark.parametrize("dated_first", [True, False])
def test_mixed_spaces(api, dated_first):
    for name in (["policy", "desk"] if dated_first else ["desk", "policy"]):
        create(api, name, CUT if name == "policy" else None)
    assert route(api, OLD).status_code == 404
    assert route(api, CUT).json()["config"]["name"] == "policy"


def test_dated_overlap(api):
    create(api, "first", OLD)
    r = api[0].post(BASE, json=config("second", CUT), headers=api[1])
    assert r.status_code == 409 and r.json()["detail"]["error"] == "policy_overlap"


def test_adjacent_dates(api):
    create(api, "expired", end=CUT)
    assert create(api, "current", CUT)["id"] == route(api, CUT).json()["id"]


def test_delete_undated(api):
    sid = create(api, "desk")["id"]
    assert api[0].delete(f"{BASE}/{sid}", headers=api[1]).status_code == 204


def test_clear_dates_removes_route_but_keeps_explicit_scoring(api):
    sid = create(api, "desk", CUT)["id"]
    assert api[0].patch(f"{BASE}/{sid}", headers=api[1], json={"effective_from":None}).status_code == 200
    assert route(api, CUT).status_code == score(api, CUT).status_code == 404
    assert score(api, CUT, f"{BASE}/{sid}/score").status_code == 201


def test_memory_and_database_agree(client, headers, monkeypatch):
    monkeypatch.setattr("jm_hosted.routers.spaces.enforce_space_limit", lambda *_: None)
    app = client, headers
    create(app, "one")
    create(app, "two")
    assert route(app, CUT).status_code == 404
    assert create(app, "policy", CUT)["id"] == route(app, CUT).json()["id"]
