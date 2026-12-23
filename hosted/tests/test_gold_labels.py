"""Exercise the DLJ endpoints with actual receipts, finals and independent SQL sessions."""

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.ext.asyncio import create_async_engine
from fastapi.testclient import TestClient

from jm_hosted.db.models import decisions, entity_epochs, gold_decisions, observations, spaces
from jm_hosted.embeddings import EmbeddingStore
from jm_hosted.storage.postgres import PostgresStore
from tests.p3_helpers import isolated_app, tenant
from tests.test_security import security_db  # noqa: F401


def image(value):
    return base64.b64encode(value.encode()).decode()


def label(n, category="cat", picture="cat"):
    return dict(
        reference_id=f"ref-{n}",
        category=category,
        factors={"weight": 0.4},
        quality=1.0,
        image_data=None if picture is None else image(picture),
    )


def create(client, headers, policy="dlj", **extra):
    response = client.post(
        "/v1/spaces",
        headers=headers,
        json=dict(
            name="Annotation",
            oracle_policy=policy,
            categories=["cat", "dog"],
            actions=["cat", "dog"],
            factors=["weight"],
            **extra,
        ),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture(params=["client", "db_client"])
def desk(request, headers, tmp_path):
    http = request.getfixturevalue(request.param)
    if request.param == "db_client":
        _, headers = tenant(http)
    http.app.state.embedding_store = EmbeddingStore(str(tmp_path / "cache"))
    return http, headers, create(http, headers)


def upload(desk, rows):
    http, h, sid = desk
    return http.post(f"/v1/spaces/{sid}/gold-labels", headers=h, json={"labels": rows})


def detect(desk, ref="query", proposed="cat", picture="cat", category="cat"):
    http, h, sid = desk
    return http.post(
        f"/v1/spaces/{sid}/mislabel/detect",
        headers=h,
        json=dict(
            reference_id=ref,
            category=category,
            label=proposed,
            image_data=image(picture) if picture is not None else None,
        ),
    )


def read(desk, path):
    http, h, sid = desk
    result = http.get(f"/v1/spaces/{sid}/{path}", headers=h)
    assert result.status_code == 200, result.text
    return result.json()


def test_gold_is_verified_without_model_issuance(desk, request):
    http, _, sid = desk
    assert read(desk, "cold-start")["gold_needed"] == 100
    result = upload(desk, [label(i) for i in range(10)])
    assert result.status_code == 201, result.text
    assert result.json()["uploaded"] == len(result.json()["receipt_ids"]) == 10
    status = read(desk, "cold-start")
    assert status["gold_count"] == 10 and status["gold_needed"] == 90
    assert status["categories_seeded"] == ["cat"] and status["categories_unseeded"] == ["dog"]
    assert read(desk, "gate")["categories"][0]["verified"] == 10
    if http.app.state.store is None:
        assert not http.app.state.scores and not http.app.state.observations
        assert all(
            row.is_gold for scope in http.app.state.gold_decisions.values() for row in scope.values()
        )
    else:
        engine = create_engine(request.getfixturevalue("migrated_url"))
        try:
            with engine.connect() as conn:
                assert (
                    conn.scalar(
                        select(func.count())
                        .select_from(gold_decisions)
                        .where(gold_decisions.c.space_id == sid, gold_decisions.c.is_gold.is_(True))
                    )
                    == 10
                )
                assert conn.scalar(select(func.count()).select_from(decisions)) == 0
                assert conn.scalar(select(func.count()).select_from(observations)) == 0
        finally:
            engine.dispose()


def test_five_image_floor_and_predictions(desk):
    assert upload(desk, [label(i) for i in range(4)] + [label(5, picture=None)]).status_code == 201
    assert detect(desk).json()["reason"] == "insufficient_gold_labels"
    assert upload(desk, [label(6)]).status_code == 201
    typical = detect(desk).json()
    assert typical["mislabel_risk"] < 0.3 and typical["simulated_embedding"]
    assert typical["nearest_labels"] == ["cat"] * 5 and typical["knn_agreement"] == 1
    assert typical["distance_to_prototype"] == pytest.approx(0, abs=1e-6)
    assert detect(desk, proposed="dog").json()["mislabel_risk"] > 0.8
    assert detect(desk, picture="unseen").json()["mislabel_risk"] > 0.5
    assert detect(desk, picture=None).json()["reason"] == "image_unavailable"
    assert detect(desk, ref="ref-0", picture=None).json()["nearest_labels"] == ["cat"] * 4


def test_gate_counts_gold_in_current_epoch(desk, request):
    http, headers, sid = desk
    assert upload(desk, [label(0)]).status_code == 201
    geometry = dict(
        categories=["cat", "dog"],
        actions=["cat", "dog"],
        factors=["weight"],
        expressions={},
        prior=[0.5],
    )
    if http.app.state.store is None:
        route = f"/v1/spaces/{sid}/epochs"
        for number in (0, 1):
            created = http.post(route, headers=headers, json=geometry)
            assert created.status_code == 201, created.text
            active = http.post(
                f"{route}/{created.json()['id']}/activate",
                headers=headers,
                json={"expected_epoch": number - 1 if number else None},
            )
            assert active.status_code == 200, active.text
    else:
        engine = create_engine(request.getfixturevalue("migrated_url"))
        try:
            with engine.begin() as conn:
                owner = conn.scalar(select(spaces.c.tenant_id).where(spaces.c.id == sid))
                conn.execute(
                    entity_epochs.insert().values(
                        id=str(uuid4()),
                        tenant_id=owner,
                        space_id=sid,
                        epoch=1,
                        state="active",
                        geometry_hash="0" * 64,
                        **geometry,
                    )
                )
        finally:
            engine.dispose()
    assert read(desk, "gate")["categories"][0]["verified"] == 0
    assert upload(desk, [label(1)]).status_code == 201
    assert read(desk, "gate")["categories"][0]["verified"] == 1
    assert read(desk, "cold-start")["gold_count"] == 2


def test_more_ground_truth_updates_prototype(desk):
    assert upload(desk, [label(i, picture="first") for i in range(5)]).status_code == 201
    before = detect(desk, picture="second").json()
    assert upload(desk, [label(10 + i, picture="second") for i in range(10)]).status_code == 201
    after = detect(desk, picture="second").json()
    assert after["mislabel_risk"] < before["mislabel_risk"]
    assert after["distance_to_prototype"] < before["distance_to_prototype"]


def test_boundaries_and_atomic_duplicate(desk):
    assert upload(desk, []).status_code == 422
    assert upload(desk, [label(i, picture=None) for i in range(101)]).status_code == 422
    assert upload(desk, [label(i, picture=None) for i in range(100)]).status_code == 201
    assert upload(desk, [label(101), label(0)]).status_code == 409
    assert upload(desk, [label(102), label(102)]).status_code == 409
    status = read(desk, "cold-start")
    assert status["gold_needed"] == 0 and not status["is_cold"] and status["gold_count"] == 100
    assert read(desk, "gate")["categories"][0]["status"] == "OPEN"
    assert upload(desk, [label(100, "dog", "dog")]).status_code == 201
    assert read(desk, "cold-start")["categories_unseeded"] == []
    assert read(desk, "cold-start")["gold_needed"] == 0


@pytest.mark.parametrize(
    "invalid",
    [
        {"image_data": "!invalid"},
        {"image_data": ""},
        {"category": "missing"},
        {"factors": {}},
        {"quality": 0.5},
    ],
)
def test_invalid_batch_does_not_seed(client, headers, tmp_path, invalid):
    client.app.state.embedding_store = EmbeddingStore(str(tmp_path))
    desk = (client, headers, create(client, headers))
    assert upload(desk, [label(1), label(2) | invalid]).status_code == 422
    assert read(desk, "cold-start")["gold_count"] == 0


def test_concurrent_batch_conflict(desk):
    def submit(n):
        return upload(desk, [label(0), label(n)]).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, [1, 2])) == [201, 409]
    assert read(desk, "cold-start")["gold_count"] == read(desk, "gate")["categories"][0]["verified"] == 2


def test_concurrent_new_references_both_reach_prototype(desk):
    def submit(start):
        picture = str(start)
        return upload(desk, [label(start + i, picture=picture) for i in range(5)]).status_code

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(submit, [0, 5])) == [201, 201]
    first = detect(desk, picture="0").json()
    second = detect(desk, picture="5").json()
    assert first["distance_to_prototype"] > 0
    assert first["distance_to_prototype"] == pytest.approx(second["distance_to_prototype"], abs=1e-6)
    assert read(desk, "cold-start")["gold_count"] == 10


def test_real_score_and_verification_seed_neighbors(desk):
    http, h, sid = desk
    assert upload(desk, [label(i) for i in range(5)]).status_code == 201
    scored = http.post(
        f"/v1/spaces/{sid}/score",
        headers={**h, "Idempotency-Key": str(uuid4())},
        json={"category": "cat", "reference": {"reference_id": "real"}, "factors": {"weight": 0.4}},
    )
    assert scored.status_code == 201, scored.text
    assert detect(desk, ref="real", picture="new").status_code == 200
    assert detect(desk, picture="new").json()["nearest_labels"] == ["cat"] * 5
    verified = http.post(
        f"/v1/spaces/{sid}/verify",
        headers=h,
        json=dict(
            receipt_id=scored.json()["receipt_id"],
            evidence_id="operator",
            executed_action="dog",
            observed_at=datetime.now(timezone.utc).isoformat(),
        ),
    )
    assert verified.status_code == 200, verified.text
    assert detect(desk, picture="new").json()["nearest_labels"][0] == "dog"
    assert detect(desk, ref="real", picture="different").status_code == 409
    assert read(desk, "cold-start")["gold_count"] == 5
    assert read(desk, "gate")["categories"][0]["verified"] == 6


def test_normal_space_is_unaffected(client, headers):
    sid = create(client, headers, "fixture")
    assert upload((client, headers, sid), [label(0)]).status_code == 409
    assert read((client, headers, sid), "gate")["categories"][0]["verified"] == 0


def test_attested_space_requires_signed_evidence(client, headers):
    sid = create(client, headers, evidence_policy="attested_only")
    assert upload((client, headers, sid), [label(0)]).status_code == 409


def test_auth_isolation_and_zdr(db_client, tmp_path):
    tid, owner = tenant(db_client)
    _, other = tenant(db_client, zdr=True)
    a, b = create(db_client, owner), create(db_client, other)
    db_client.app.state.embedding_store = EmbeddingStore(str(tmp_path))
    assert upload((db_client, owner, a), [label(i) for i in range(5)]).status_code == 201
    assert upload((db_client, other, b), [label(1)]).status_code == 403
    assert upload((db_client, other, b), [label(1, picture=None)]).status_code == 201
    assert detect((db_client, other, b), picture=None).json()["reason"] == "insufficient_gold_labels"
    assert detect((db_client, other, a)).status_code == 404
    assert detect((db_client, {}, a)).status_code == 401
    key = db_client.post(f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"}).json()
    assert (
        upload((db_client, {"Authorization": "Bearer " + key["api_key"]}, a), [label(9)]).status_code
        == 403
    )


def test_postgres_reference_set_survives_restart(security_db, tmp_path):
    url, schema, _ = security_db

    def app():
        store = PostgresStore(
            url,
            engine=create_async_engine(url, connect_args={"server_settings": {"search_path": schema}}),
        )
        instance = isolated_app(url, store)
        instance.state.embedding_store = EmbeddingStore(str(tmp_path / "cache"))
        return instance

    with TestClient(app()) as first:
        _, owner = tenant(first)
        sid = create(first, owner)
        result = upload((first, owner, sid), [label(i) for i in range(5)])
        assert result.status_code == 201, result.text
    with TestClient(app()) as second:
        desk = (second, owner, sid)
        assert detect(desk).json()["mislabel_risk"] == 0
        assert read(desk, "gate")["categories"][0]["reported_count"] == 5
        assert upload(desk, [label(1)]).status_code == 409


def test_oversized_stream_and_decoded_image(client, headers, monkeypatch):
    from jm_hosted.routers import labels

    sid = create(client, headers)
    desk = (client, headers, sid)
    assert (
        upload(
            desk,
            [label(0) | {"image_data": base64.b64encode(b"x" * (labels.MAX_IMAGE_BYTES + 1)).decode()}],
        ).status_code
        == 422
    )
    monkeypatch.setattr(labels, "MAX_BODY", 32)
    assert upload(desk, [label(1)]).status_code == 413
    assert read(desk, "cold-start")["gold_count"] == 0


def test_cache_failure_does_not_commit_partial_batch(client, headers, monkeypatch):
    async def unavailable(_):
        raise OSError("cache unavailable")

    desk = (client, headers, create(client, headers))
    monkeypatch.setattr(client.app.state.embedding_store, "compute", unavailable)
    assert upload(desk, [label(1, picture=None), label(2)]).status_code == 503
    assert read(desk, "cold-start")["gold_count"] == 0


def test_deleted_space_does_not_seed_replacement(desk):
    http, h, sid = desk
    assert upload(desk, [label(i) for i in range(5)]).status_code == 201
    assert http.delete(f"/v1/spaces/{sid}", headers=h).status_code == 204
    assert detect(desk).status_code == 404
    replacement = (http, h, create(http, h))
    assert read(replacement, "cold-start")["gold_count"] == 0
    assert detect(replacement).json()["mislabel_risk"] is None


def test_both_mounts(api_environment, monkeypatch):
    import combined_app
    from fastapi.testclient import TestClient
    from jm_hosted.main import create_app

    app = create_app(in_memory=True)
    monkeypatch.setattr(combined_app.app, "state", app.state)
    for application, prefix in ((app, "/v1"), (combined_app.app, "/jm/v1")):
        # Exercise routing without starting the unrelated legacy app lifespan.
        http = TestClient(application)
        path = f"{prefix}/spaces/{uuid4()}"
        auth = {"X-API-Key": "demo-owner-a"}
        try:
            responses = [
                http.get(path + "/cold-start", headers=auth),
                http.post(path + "/gold-labels", headers=auth, json={"labels": [label(1)]}),
                http.post(
                    path + "/mislabel/detect",
                    headers=auth,
                    json={"reference_id": "query", "category": "cat", "label": "cat"},
                ),
            ]
            assert all(
                r.status_code == 404 and r.json()["detail"] == "Space not found" for r in responses
            )
        finally:
            http.close()
