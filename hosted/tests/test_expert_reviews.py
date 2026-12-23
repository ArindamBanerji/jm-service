from datetime import datetime, timezone

from tests.p3_helpers import score, space, tenant


def test_personal_review_is_durable_and_isolated(db_client):
    tid, headers = tenant(db_client)
    sid = space(db_client, headers)
    base = f"/v1/spaces/{sid}"
    first = score(db_client, headers, sid, .35)
    second = score(db_client, headers, sid, .6)
    def read(path, h=headers):
        r = db_client.get(base + path, headers=h)
        assert r.status_code == 200, r.text
        return r.json()

    assert read("/feedback/pending?sort=newest&limit=1")["has_more"]
    row, = read("/feedback/pending?sort=newest&limit=1&offset=1")["items"]
    assert row["receipt_id"] == first["receipt_id"] and row["factors"] == {"age": .35}
    assert row["confidence"] == max(a["probability"] for a in first["ranked"])
    payload = dict(receipt_id=first["receipt_id"], correct_action="wait" if first["action"] == "do" else "do",
                   reason="The supporting document is missing.", queue_review=True)
    correction = db_client.post(base + "/feedback", headers=headers, json=payload)
    assert correction.status_code == 200, correction.text
    assert not correction.json()["applied"]
    assert db_client.post(base + "/feedback", headers=headers, json=payload).status_code == 409
    stale_agree = db_client.post(base + "/verify?pending_review=true", headers=headers, json=dict(
        receipt_id=first["receipt_id"], executed_action=first["action"], evidence_id="expert-agree",
        observed_at=datetime.now(timezone.utc).isoformat()))
    assert stale_agree.status_code == 409 and "already recorded" in stale_agree.json()["detail"]
    item, = read("/feedback/history?mine=true")["items"]
    assert item["reason"] == payload["reason"] and item["reference_id"] == row["reference_id"]
    assert item["original_action"] == first["action"]
    assert read("/feedback/stats?mine=true")["expert"] == dict(submitted=1, changed=0, categories_influenced=0, shifts={})
    assert [r["receipt_id"] for r in read("/feedback/pending?sort=newest")["items"]] == [second["receipt_id"]]
    verifier = db_client.post(f"/v1/tenants/{tid}/keys",headers=headers,json={"role":"verifier"}).json()
    other = {"Authorization": "Bearer " + verifier["api_key"]}
    assert read("/feedback/history?mine=true", other)["items"] == []
    assert read("/feedback/stats?mine=true", other)["expert"]["submitted"] == 0
    assert db_client.post(base + "/verify", headers=headers, json=dict(receipt_id=second["receipt_id"],
        observed_at=datetime.now(timezone.utc).isoformat(), evidence_id="expert-agree", executed_action=second["action"])).status_code == 200
    assert read("/feedback/pending?sort=newest")["items"] == []
    assert read("/gate")["categories"][0]["verified"] == 1


def test_disabled_reviews_and_invalid_reason(db_client):
    _, headers = tenant(db_client)
    sid = space(db_client, headers)
    base = f"/v1/spaces/{sid}/feedback"
    receipt = score(db_client, headers, sid)
    payload = dict(receipt_id=receipt["receipt_id"], correct_action="wait" if receipt["action"]=="do" else "do", queue_review=True)
    assert db_client.post(base, headers=headers, json={**payload, "reason":"x"*501}).status_code == 422
    assert db_client.put(base+"/config",headers=headers,json={"enabled":False}).status_code == 200
    assert db_client.post(base,headers=headers,json=payload).status_code == 403
    assert db_client.get(base+"/stats?mine=true",headers=headers).json()["expert"]["submitted"] == 0


def test_development_expert_queue(client, headers):
    sid = space(client, headers)
    receipt = score(client, headers, sid)
    base = f"/v1/spaces/{sid}/feedback"
    row, = client.get(base + "/pending?sort=newest", headers=headers).json()["items"]
    assert row["receipt_id"] == receipt["receipt_id"]
    response = client.post(base, headers=headers, json=dict(receipt_id=row["receipt_id"],
        correct_action="wait" if row["action"] == "do" else "do", queue_review=True, reason="Manual review"))
    assert response.status_code == 200 and not response.json()["applied"]
    assert client.get(base + "/pending?sort=newest", headers=headers).json()["items"] == []
    assert client.get(base + "/history?mine=true", headers=headers).json()["items"][0]["reason"] == "Manual review"
    assert client.get(base + "/stats?mine=true", headers=headers).json()["expert"]["submitted"] == 1


def test_queued_review_impact_after_gate_opens(db_client):
    _, headers = tenant(db_client)
    sid = space(db_client, headers)
    base = f"/v1/spaces/{sid}"
    initial = score(db_client, headers, sid, .3)
    action = "wait" if initial["action"] == "do" else "do"
    result = db_client.post(base + "/feedback", headers=headers, json=dict(
        receipt_id=initial["receipt_id"], correct_action=action, queue_review=True))
    assert result.status_code == 200 and not result.json()["applied"]
    for _ in range(35):
        row = score(db_client, headers, sid, .3)
        agree = db_client.post(base + "/verify?pending_review=true", headers=headers, json=dict(
            receipt_id=row["receipt_id"], executed_action=row["action"], evidence_id="expert-agree",
            observed_at=datetime.now(timezone.utc).isoformat()))
        assert agree.status_code == 200, agree.text
        if agree.json()["gate"]["status"] == "OPEN":
            break
    event, = db_client.get(base + "/feedback/history?mine=true", headers=headers).json()["items"]
    assert event["applied"]
    delta = event["score_after"] - event["score_before"]
    assert delta > 0
    stats = db_client.get(base + "/feedback/stats?mine=true", headers=headers).json()["expert"]
    assert stats == dict(submitted=1, changed=1, categories_influenced=1, shifts={action: delta})
