from datetime import date, datetime, timezone, timedelta
from uuid import uuid4

import pytest

from jm_hosted.billing.metering import ScoreLimitExceeded
from jm_hosted.billing.tiers import next_month
from tests.ops_helpers import account
from tests.p3_helpers import score, space
from tests.test_uncertainty import verify


@pytest.mark.parametrize("tier,limits", [("free",(10000,1,0,0)), ("starter",(100000,10,100,5)),
                                         ("pro",(500000,25,None,100)), ("enterprise",(None,None,None,None))])
def test_allowances_and_period(db_client, tier, limits):
    _, h = account(db_client, tier)
    sid = space(db_client, h)
    score(db_client, h, sid)
    data = db_client.get("/v1/usage", headers=h).json()
    assert data["tier"] == tier
    assert tuple(data[k] for k in ("decisions_limit","spaces_limit","entities_limit","scans_limit")) == limits
    assert (data["decisions_this_month"],data["spaces_used"],data["scans_this_month"]) == (1,1,0)
    assert data["usage_pct"] == (1 / limits[0] if limits[0] else 0)
    today = datetime.now(timezone.utc).date()
    assert data["billing_period_start"] == today.replace(day=1).isoformat()
    assert date.fromisoformat(data["billing_period_end"]) - today == timedelta(days=data["days_remaining"])


def test_month_boundary_and_exemption(client, headers, created_space, sample_score_input):
    now = datetime.now(timezone.utc).date()
    sid = created_space
    def issue():
        return client.post(f"/v1/spaces/{sid}/score", json=sample_score_input,
                           headers={**headers, "Idempotency-Key": str(uuid4())})
    previous_month = (now.replace(day=1) - timedelta(days=1)).replace(day=1)
    client.app.state.monthly_scores["tenant-a", previous_month] = 10000
    receipt = issue()
    assert receipt.status_code == 201
    client.app.state.monthly_scores["tenant-a",now.replace(day=1)] = 10000
    blocked = issue()
    assert blocked.status_code == 429
    assert blocked.json()["resets_at"] == next_month(now).isoformat()+"T00:00:00Z"
    assert blocked.json()["decisions_used"] == blocked.json()["decisions_limit"] == 10000
    verify(client, headers, sid, receipt.json())
    client.app.state.settings.jm_rate_limit_exempt_keys.add("demo-owner-a")
    assert issue().status_code == 201


def test_leap_february():
    e = ScoreLimitExceeded("tenant","free",10000,datetime(2028,2,29,23,59,59,tzinfo=timezone.utc))
    assert e.retry_after == 1 and e.body["resets_at"] == "2028-03-01T00:00:00Z"


def test_usage_requires_authentication(db_client):
    assert db_client.get("/v1/usage").status_code == 401


def test_custom_enterprise_limits_are_tenant_scoped(db_client, monkeypatch):
    import json
    tid, h = account(db_client, "enterprise")
    monkeypatch.setenv("JM_ENTERPRISE_LIMITS", json.dumps({tid: {"decision_limit": 1, "max_spaces": 2, "scans_limit": 3}}))
    sid = space(db_client, h)
    score(db_client, h, sid)
    data = db_client.get("/v1/usage", headers=h).json()
    assert (data["decisions_limit"], data["spaces_limit"], data["scans_limit"]) == (1, 2, 3)
    body = {"reference": {"reference_id":"cap"}, "category":"routine", "factors":{"age": .4}}
    assert db_client.post(f"/v1/spaces/{sid}/score", headers={**h, "Idempotency-Key":str(uuid4())}, json=body).status_code == 429
    _, other = account(db_client, "enterprise")
    assert db_client.get("/v1/usage", headers=other).json()["decisions_limit"] is None
