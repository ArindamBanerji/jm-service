from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from tests.p3_helpers import score, space, tenant


def _verify(client: TestClient, headers: dict[str, str], space_id: str, receipt: dict) -> None:
    response = client.post(f"/v1/spaces/{space_id}/verify", headers=headers, json={
        "receipt_id": receipt["receipt_id"], "evidence_id": "observed",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "executed_action": receipt["action"],
    })
    assert response.status_code == 200, response.text


def test_verify_debug_logs(db_client: TestClient, monkeypatch, capsys) -> None:
    monkeypatch.setenv("JM_VERIFY_DEBUG", "true")
    _, headers = tenant(db_client)
    space_id = space(db_client, headers)
    receipt = score(db_client, headers, space_id)
    _verify(db_client, headers, space_id, receipt)

    output = capsys.readouterr().err
    assert "[VERIFY-DEBUG]" in output
    for event in ("score_receipt_stored", "receipt_received", "receipt_lookup_result",
                  "receipt_data", "evidence_validation", "observed_at_validation",
                  "executed_action_validation", "learning_guard", "transaction_commit",
                  "final_outcome"):
        assert f'"event":"{event}"' in output, output
    assert f'"receipt_id":"{receipt["receipt_id"]}"' in output


def test_verify_debug_off(db_client: TestClient, monkeypatch, capsys) -> None:
    monkeypatch.delenv("JM_VERIFY_DEBUG", raising=False)
    _, headers = tenant(db_client)
    space_id = space(db_client, headers)
    _verify(db_client, headers, space_id, score(db_client, headers, space_id))

    assert "[VERIFY-DEBUG]" not in capsys.readouterr().err
