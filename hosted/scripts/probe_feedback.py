"""Run from hosted/ against a local database-backed uvicorn on the given port."""
import argparse
from datetime import datetime, timezone
from uuid import uuid4

import httpx


def run(port: int) -> None:
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
        registration = client.post("/register", json={"email": f"{uuid4()}@example.test"})
        registration.raise_for_status()
        client.headers["Authorization"] = "Bearer " + registration.json()["api_key"]
        space = client.post("/v1/spaces", json={"name": "feedback-probe", "categories": ["escalate"],
            "actions": ["do", "wait"], "factors": ["risk"], "oracle_policy": "fixture"})
        space.raise_for_status()
        path = "/v1/spaces/" + space.json()["id"]
        decisions = []
        for index in range(20):
            response = client.post(path + "/score", headers={"Idempotency-Key": str(uuid4())},
                json={"category": "escalate", "reference": {"reference_id": f"case_{chr(97 + index)}"},
                      "factors": {"risk": 0.3}})
            response.raise_for_status()
            decisions.append(response.json())
        for decision in decisions:
            response = client.post(path + "/verify", json={"receipt_id": decision["receipt_id"],
                "evidence_id": "observed", "executed_action": decision["action"],
                "observed_at": datetime.now(timezone.utc).isoformat()})
            response.raise_for_status()
        gate = client.get(path + "/gate")
        gate.raise_for_status()
        print("Gate", gate.text)
        assert gate.json()["categories"][0]["status"] == "OPEN"
        last = decisions[-1]
        response = client.post(path + "/feedback", json={"receipt_id": last["receipt_id"],
            "correct_action": "wait" if last["action"] == "do" else "do"})
        print(response.status_code, list(response.headers.multi_items()), response.text)
        if response.status_code == 403:
            paths = {"Feedback is disabled": "FeedbackEngine._require_enabled -> _process",
                     "Insufficient key role": "require_role",
                     "Feedback learning is unavailable for ZDR receipts": "_db_context"}
            print("Denial path", paths.get(response.json().get("detail"), "unknown"))
        response.raise_for_status()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    run(parser.parse_args().port)
