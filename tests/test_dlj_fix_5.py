"""Regression coverage for bounded reports, project authority and client retries."""
import asyncio
import json
from datetime import datetime, timezone
from io import BytesIO
import subprocess
from unittest.mock import Mock
from uuid import UUID

from fastapi import HTTPException
import pandas as pd
import pytest
from sqlalchemy import select
from starlette.datastructures import UploadFile

import jm_service
import projects_router
from backend.static import dlj_client
from db.models import Annotator, ApiKey, Engine, LabelLog, ProjectInvite, ProjectMember
from jm_core import DomainConfig, JudgmentMemoryEngine
from label_health import api
from label_health.analyze import run_analysis
from safety.preprocessor import parse_annotation_json, preprocess
from tests.harness.conftest import asyncpg_backend as anyio_backend, db_engine, factory, wire
from tests.harness.fixtures.factory import Wire


@pytest.mark.parametrize("data", [
    b"label_id,category,factor_a\n" + b"label,A,0\n" * 10001,
    (",".join(f"factor_{i}" for i in range(65)) + "\n").encode(),
], ids=["row-limit", "factor-limit"])
def test_report_limits_precede_pandas(monkeypatch, data: bytes) -> None:
    def unexpected(*args, **kwargs):
        pytest.fail("pandas allocated before report admission")
    monkeypatch.setattr(pd, "read_csv", unexpected)
    with pytest.raises(HTTPException) as failure:
        api._run_sync(data, "json")
    assert failure.value.status_code == 413


@pytest.mark.anyio
async def test_report_cancels_and_reaps_worker(monkeypatch) -> None:
    children = []
    start = subprocess.Popen

    def capture(*args, **kwargs):
        child = start(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(api.subprocess, "Popen", capture)
    monkeypatch.setattr(api, "_TIMEOUT", .05)
    monkeypatch.setattr(api, "_slots", asyncio.Semaphore(1))
    upload = UploadFile(BytesIO(b"sample"), filename="example.csv")
    with pytest.raises(HTTPException) as failure:
        await api._analyze(upload, "json")
    assert failure.value.status_code == 504
    assert len(children) == 1 and children[0].poll() is not None
    assert not api._slots.locked()


def test_binary_reverification_uses_top_two_gap(monkeypatch) -> None:
    config = DomainConfig("check", "Check", ["quality", "difficulty"], ["A"], ["yes", "no"])
    df = pd.DataFrame([{"category": "A", "quality": .4, "difficulty": .5,
                        "verified_outcome": True}] * 2)
    monkeypatch.setattr(JudgmentMemoryEngine, "score_readonly_batch",
                        lambda self, items: [{"yes": .52, "no": .48}, {"yes": .85, "no": .15}])
    assert run_analysis(df, config)["cost_projection"]["labels_needing_reverification"] == 1


def test_sensitive_factor_names_rejected_without_echoing_name() -> None:
    with pytest.raises(HTTPException) as failure:
        preprocess({"metadata": {"factors": {"person@example.com": 0.5}}})
    assert failure.value.status_code == 422
    assert "person@example.com" not in str(failure.value.detail)


def test_annotation_record_limit_and_invalid_results() -> None:
    with pytest.raises(HTTPException) as too_many:
        parse_annotation_json([{"annotations": [{"result": []}] * 3}], max_records=2)
    assert too_many.value.status_code == 422
    with pytest.raises(HTTPException) as bad_type:
        parse_annotation_json([{"annotations": [{"result": 1}]}])
    assert bad_type.value.status_code == 422


def test_prediction_key_survives_user_retry(monkeypatch) -> None:
    client = dlj_client.DLJClient("https://example.test", "test")
    send = Mock()
    monkeypatch.setattr(client, "_request", send)
    monkeypatch.setattr(dlj_client.time, "time", lambda: 6000.0)
    client.import_predictions("alpha", [{"a": 1, "b": 2}])
    client.import_predictions("alpha", [{"b": 2, "a": 1}])
    client.import_predictions("beta", [{"a": 1, "b": 2}])
    monkeypatch.setattr(dlj_client.time, "time", lambda: 6060.0)
    client.import_predictions("alpha", [{"a": 1, "b": 2}])
    client.import_predictions("alpha", [{"b": 2, "a": 1}], timestamp_minute=100)
    keys = [call.kwargs["json"]["request_key"] for call in send.call_args_list]
    assert keys[0] == keys[1] == keys[4] and len(set(keys)) == 3


@pytest.mark.anyio
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
async def test_legacy_route_rejects_nonfinite(wire: Wire, value: str) -> None:
    account = (await wire.request("POST", "/v1/register", json={"name": "Legacy"})).json()
    headers = {"X-Api-Key": account["api_key"]}
    created = (await wire.request("POST", "/v1/domains", headers=headers, status=201, json={
        "name": "Finite", "factors": ["quality", "difficulty"], "categories": ["A"],
        "actions": ["yes", "no"]})).json()
    domain = created["domain_id"]
    response = await wire.client.post(f"/v1/domains/{domain}/score", headers=headers,
                                      json={"category": "A", "factors": {"quality": value}})
    assert response.status_code == 422
    with jm_service.get_db() as database:
        assert database.execute("SELECT count(*) FROM decision_log WHERE domain_id = ?", (domain,)).fetchone()[0] == 0


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["grant_admin", "overwrite_admin"])
async def test_admin_invite_cannot_change_admin_access(wire: Wire, monkeypatch, case: str) -> None:
    project = (await wire.request("POST", "/v1/projects", status=201, json={
        "name": "Team", "public_domain_id": "team", "categories": ["A"], "factors": ["a", "b"]})).json()["id"]
    issuer = await wire.factory.user("issuer")
    recipient = await wire.factory.user("recipient")
    async with wire.factory.sessions.begin() as session:
        actor = (await session.scalars(select(ApiKey).where(ApiKey.tenant_id == "recipient"))).one()
        actor.signup_email = "recipient@example.test"
        actor.email_verified_at = datetime.now(timezone.utc)
    members = f"/v1/projects/{project}/members"
    await wire.request("POST", members, status=201, json={"member_tenant_id": "issuer", "role": "admin"})
    if case == "overwrite_admin":
        await wire.request("POST", members, status=201, json={"member_tenant_id": "recipient", "role": "admin"})
    sent = []

    async def mail(address, subject, html):
        sent.append(html.split("Invitation code: ")[1].split("<")[0])
        return True

    monkeypatch.setattr(projects_router, "send_email", mail)
    invites = f"/v1/projects/{project}/invites"
    invite = (await wire.request("POST", invites, headers={"X-Api-Key": issuer}, status=201,
                                 json={"email": "recipient@example.test", "role": "reviewer"})).json()["id"]
    if case == "grant_admin":
        async with wire.factory.sessions.begin() as session:
            invitation = await session.get(ProjectInvite, UUID(invite))
            assert invitation is not None
            invitation.role = "admin"
    await wire.request("POST", f"{invites}/{invite}/accept", headers={"X-Api-Key": recipient}, status=403,
                       json={"token": sent[0]})
    async with wire.factory.sessions() as session:
        role = await session.scalar(select(ProjectMember.role).where(
            ProjectMember.project_id == UUID(project), ProjectMember.member_tenant_id == "recipient"))
        assert role == ("admin" if case == "overwrite_admin" else None)

@pytest.mark.anyio
async def test_config_and_project_reject_private_factor_names(wire: Wire) -> None:
    name = "person@example.test"
    for path, headers, body in [
        ("/v1/projects", {}, {"name": "Schema", "public_domain_id": "schema", "categories": ["A"],
                              "factors": ["quality", name]}),
        ("/v1/label-studio/configure", {"X-LS-Token": "harness-ls"},
         {"domain_id": "studio", "project_id": "p", "factor_map": {name: "data.q", "quality": "data.z"}}),
    ]:
        response = await wire.request("POST", path, headers=headers, json=body, status=422)
        assert name not in response.text


@pytest.mark.anyio
async def test_malformed_connector_exposes_health_and_recovers(wire: Wire) -> None:
    config = wire.directory / "connector.json"
    config.write_text("{malformed", encoding="utf-8")
    health = await wire.request("GET", "/v1/label-studio/health")
    assert health.json()["status"] == "DEGRADED" and health.json()["detail"]
    headers = {"X-LS-Token": "harness-ls"}
    await wire.request("POST", "/v1/label-studio/setup", headers=headers, json={"project": "p"}, status=503)
    config.write_text(json.dumps({"tenant\0" + "p" * 201: {
        "domain_id": "studio", "project_id": "p", "factor_map": {"x": "data.x", "y": "data.y"}}}),
        encoding="utf-8")
    assert (await wire.request("GET", "/v1/label-studio/health")).json()["status"] == "DEGRADED"
    config.write_text("{}", encoding="utf-8")
    await wire.request("POST", "/v1/label-studio/setup", headers=headers, json={"project": "p"})
    assert (await wire.request("GET", "/v1/label-studio/health")).json()["status"] == "UP"


@pytest.mark.anyio
async def test_bad_multipart_boundary_returns_bad_request(wire: Wire) -> None:
    reply = await wire.client.post("/v1/label-health/analyze", content=b"broken",
                                   headers={"Content-Type": "multipart/form-data"})
    assert reply.status_code == 400 and reply.json()["detail"]


def test_download_client_honors_retry_after(monkeypatch) -> None:
    client = dlj_client.DLJClient("https://example.test", "test")
    responses = [Mock(status_code=429, headers={"Retry-After": "150"}),
                 Mock(status_code=503, headers={}), Mock(status_code=200)]
    monkeypatch.setattr(client.session, "request", Mock(side_effect=responses))
    sleep = Mock()
    monkeypatch.setattr(dlj_client.time, "sleep", sleep)
    assert client._request("GET", "/v1/projects") is responses[-1]
    assert [call.args for call in sleep.call_args_list] == [(60,), (1.0,)]

@pytest.mark.anyio
async def test_batch_persists_same_scores_counts_and_versions_as_single_items(wire: Wire) -> None:
    domains = [await wire.factory.domain(name) for name in ("batched", "individual")]
    items = [{"label_id": f"row-{i}", "category": "A" if i % 2 else "B", "annotator_id": "tester",
              "factors": {"quality": i / 4, "difficulty": .3}} for i in range(4)]
    async def submit(name, key, rows):
        return (await wire.request("POST", f"/v1/projects/{name}/labels/batch",
                                   json={"request_key": key, "items": rows})).json()["results"]
    for start in (0, 2):
        group = items[start:start + 2]
        batched = await submit("batched", f"group-{start}", group)
        for index, row in enumerate(group):
            single, = await submit("individual", row["label_id"], [row])
            assert {k: v for k, v in batched[index].items() if k != "decision_id"} == {
                k: v for k, v in single.items() if k != "decision_id"}
    conflict = await wire.request("POST", "/v1/projects/batched/labels/batch", status=409,
                                  json={"request_key": "conflict", "items": [
                                      {**items[0], "label_id": "must-rollback"}, items[0]]})
    assert "item 1" in conflict.json()["detail"]
    async with wire.factory.sessions() as session:
        for domain in domains:
            engine = (await session.scalars(select(Engine).where(Engine.domain_id == domain))).one()
            assert engine.version == engine.state_json["total_decisions"] == 4
            assert await session.scalar(select(Annotator.label_count).where(Annotator.domain_id == domain)) == 4
            labels = set(await session.scalars(select(LabelLog.label_id).where(LabelLog.domain_id == domain)))
            assert labels == {item["label_id"] for item in items}
