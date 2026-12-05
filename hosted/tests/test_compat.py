from __future__ import annotations

import json
from typing import cast
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient


def compat_body(client: TestClient, space_id: str, score_input: dict) -> dict:
    actions = list(cast(FastAPI, client.app).state.spaces[("tenant-a", UUID(space_id))].config.actions)
    return {"space_id": space_id, "state": json.dumps(score_input),
            "questions": {"route": {"type": "choice", "options": actions}}}


def test_valid_choice_returns_receipt(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    response = client.post("/v1/compat/systemone", headers=headers,
                           json=compat_body(client, created_space, sample_score_input))
    assert response.status_code == 201
    body = response.json()
    assert body["answers"]["route"] == body["jm"]["ranked"][0] and body["jm"]["receipt_id"]


def test_matches_native_top_action(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    compat = client.post("/v1/compat/systemone", headers=headers,
                         json=compat_body(client, created_space, sample_score_input)).json()
    native = client.post(f"/v1/spaces/{created_space}/score", headers={**headers, "Idempotency-Key": "624ce2a1-b560-4aa9-b3bb-9e6df534719e"},
                         json=sample_score_input).json()
    assert compat["answers"]["route"]["action"] == native["action"]


def test_reject_prose(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    body = compat_body(client, created_space, sample_score_input)
    body["state"] = "Please recommend a route"
    assert client.post("/v1/compat/systemone", headers=headers, json=body).status_code == 422


def test_reject_noul(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    body = compat_body(client, created_space, sample_score_input)
    body["questions"]["route"]["type"] = "noul"
    assert client.post("/v1/compat/systemone", headers=headers, json=body).status_code == 422


def test_reject_score_type(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    body = compat_body(client, created_space, sample_score_input)
    body["questions"]["route"]["type"] = "score"
    assert client.post("/v1/compat/systemone", headers=headers, json=body).status_code == 422


def test_reject_multiple_questions(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    body = compat_body(client, created_space, sample_score_input)
    body["questions"]["another"] = body["questions"]["route"]
    assert client.post("/v1/compat/systemone", headers=headers, json=body).status_code == 422


def test_reject_wrong_options(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    body = compat_body(client, created_space, sample_score_input)
    body["questions"]["route"]["options"][0] = "not_an_action"
    assert client.post("/v1/compat/systemone", headers=headers, json=body).status_code == 422


def test_reject_wrong_order(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    body = compat_body(client, created_space, sample_score_input)
    body["questions"]["route"]["options"].reverse()
    assert client.post("/v1/compat/systemone", headers=headers, json=body).status_code == 422


def test_counts_as_one_score(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    before = cast(FastAPI, client.app).state.usage_counts.get("tenant-a", 0)
    response = client.post("/v1/compat/systemone", headers=headers,
                           json=compat_body(client, created_space, sample_score_input))
    assert response.status_code == 201 and cast(FastAPI, client.app).state.usage_counts["tenant-a"] == before + 1


def test_compat_replay_is_free(client: TestClient, headers: dict, created_space: str, sample_score_input: dict) -> None:
    body = compat_body(client, created_space, sample_score_input)
    first = client.post("/v1/compat/systemone", headers=headers, json=body)
    second = client.post("/v1/compat/systemone", headers=headers, json=body)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json() == second.json() and cast(FastAPI, client.app).state.usage_counts["tenant-a"] == 1
