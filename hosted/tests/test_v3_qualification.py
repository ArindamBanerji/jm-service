"""Full-stack pilot journeys, dialect rehearsals and contention measurements."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import sqlite3
from contextlib import closing
from pathlib import Path
from time import perf_counter
from typing import Any, TYPE_CHECKING

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import (
    create_engine,
    delete,
    event,
    func,
    insert,
    inspect,
    select,
    update,
)
from sqlalchemy.engine import make_url
from typing import cast
from uuid import UUID
from jm_hosted.scoring.oracle import TrustedEvidence

from jm_hosted.conservation import partitions
from jm_hosted.worker import dream_tick
from jm_hosted.db.models import (
    decisions,
    entities,
    entity_epochs,
    entity_links,
    entity_maps,
    observations,
    spaces,
)
from jm_hosted.propagation import engine
from jm_hosted.propagation.router import RuleWrite, install
from jm_hosted.propagation.rules import Rule
from jm_hosted.propagation.worker import claim, process
from jm_hosted.storage.entity_dream import claim_runs, create_rule, enqueue_run
from jm_hosted.storage import flows
from jm_hosted.propagation.schema_027 import effects, rules, work
from jm_hosted.safety.entity_keys import open_sealed, seal
from jm_hosted.purge import run_queue
from jm_hosted.storage.postgres import PostgresStore
from tests.p3_helpers import space, tenant
from tests.test_tenant_conservation import configure, decision_row, uid
from jm_hosted.db.models import entity_dependencies
from tests.test_propagation import FIELDS, Graph
from jm_hosted.models import SpaceCreate, VerifyIn
from jm_hosted.config import Settings
from jm_hosted.regime.detector import RegimeDetector
from jm_hosted.regime.qualification import QualificationEngine
from types import SimpleNamespace
from fastapi import Request
from jm_hosted.storage.flows import verify


if not TYPE_CHECKING:
    from tests.test_concurrency import pg_schema

    from tests.test_recovery import recovery_db


@pytest.fixture(params=["sqlite", "postgresql"])
def pilot_backend(request: pytest.FixtureRequest) -> Iterator[tuple[TestClient, str]]:
    if request.param == "sqlite":
        yield (
            request.getfixturevalue("db_client"),
            request.getfixturevalue("migrated_url"),
        )
    else:
        pilot_db = request.getfixturevalue("recovery_db")
        yield pilot_db.client, pilot_db.url.render_as_string(hide_password=False)


@pytest.mark.parametrize(
    "source,target,relationship",
    [
        # Clinical encounter → responsible clinician; dealer repair order → intake system.
        ("project", "person", "member"),
        ("project", "system", "intake"),
    ],
)
def test_verified_pilot(
    pilot_backend: tuple[TestClient, str],
    source: str,
    target: str,
    relationship: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def skip_regime_reconstruction(*_args: Any, **_kwargs: Any) -> None:
        # This pilot exercises entity propagation and verification.  Its entity
        # factors are sealed envelopes; regime replay is covered independently.
        return None

    monkeypatch.setattr(
        flows, "_reconstruct_regime_events", skip_regime_reconstruction
    )
    client, migrated_url = pilot_backend
    state = cast(FastAPI, client.app).state
    tid, owner = tenant(client)
    category, actions = (
        ("triage", ["refer", "observe"])
        if relationship == "member"
        else ("repair", ["inspect", "defer"])
    )
    created = client.post(
        "/v1/spaces",
        headers=owner,
        json={
            "name": category,
            "categories": [category],
            "actions": actions,
            "factors": ["indicator"],
            "oracle_policy": "fixture",
        },
    )
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    configure(client, tid, owner, migrated_url)
    fields = {source: {"age", "resolved_action"}, target: {"derived", "age"}}
    monkeypatch.setenv("JM_V3_PROPAGATION", "true")
    monkeypatch.setenv(
        "JM_V3_PROPAGATION_FIELDS",
        json.dumps({sid: {k: sorted(v) for k, v in fields.items()}}),
    )
    state.settings = state.settings.model_copy(
        update={
            "jm_v3_agents": True,
            "jm_v3_propagation": True,
            "entity_features_enabled": True,
            "jm_v3_propagation_fields": {sid: fields},
        }
    )
    db = create_engine(migrated_url)
    root, peer = uid(), uid()
    base = f"/v1/spaces/{sid}"
    try:
        with db.begin() as conn:
            for kind, ident in ((source, root), (target, peer)):
                conn.execute(
                    insert(entities).values(
                        tenant_id=tid,
                        space_id=sid,
                        entity_type=kind,
                        id=ident,
                        display_name=kind,
                        state=seal({"age": 20}, tid, "entity.state"),
                    )
                )
            conn.execute(
                insert(entity_links).values(
                    tenant_id=tid,
                    id=uid(),
                    source_entity_id=root,
                    target_entity_id=peer,
                    link_type=relationship,
                )
            )
            conn.execute(
                insert(entity_maps).values(
                    space_id=sid,
                    revision=1,
                    definition={
                        "fields": {
                            "age": [
                                {
                                    "path": "state.age",
                                    "kind": "number",
                                    "minimum": 0,
                                    "maximum": 100,
                                }
                            ],
                            "outcomes": [
                                {
                                    "path": "state.derived",
                                    "kind": "number",
                                    "minimum": 0,
                                    "maximum": 1,
                                }
                            ],
                        },
                        "mappings": [
                            {
                                "entity_type": kind,
                                "category": category,
                                "factors": {
                                    "indicator": "age" if kind == source else "outcomes"
                                },
                            }
                            for kind in (source, target)
                        ],
                    },
                )
            )
            conn.execute(
                insert(entity_epochs).values(
                    id=uid(),
                    tenant_id=tid,
                    space_id=sid,
                    epoch=1,
                    state="active",
                    geometry_hash="pilot",
                    categories=[category],
                    actions=actions,
                    factors=["indicator"],
                    expressions={},
                    prior=[0.1, 0.9],
                )
            )
        rule = client.post(
            base + "/propagation-rules",
            headers=owner,
            json={
                "definition": {
                    "trigger_entity_type": source,
                    "trigger_field": "resolved_action",
                    "direction": "out",
                    "target_relationship": relationship,
                    "target_type": target,
                    "target_field": "derived",
                    "rule_type": "increment",
                    "delta": 1,
                    "when_equals": actions[0],
                    "overflow": "first_n",
                }
            },
        )
        assert rule.status_code == 201, rule.text
        agents = []
        for kind in (source, target):
            reg = client.post(
                base + "/agents",
                headers=owner,
                json={
                    "name": kind,
                    "allowed_entity_types": [source, target]
                    if kind == target
                    else [source],
                    "allowed_categories": [category],
                    "read_fields": sorted(fields[target] | fields[source])
                    if kind == target
                    else sorted(fields[kind]),
                },
            )
            assert reg.status_code == 201, reg.text
            aid = reg.json()["agent_id"]
            key = client.post(
                f"/v1/tenants/{tid}/keys", headers=owner, json={"role": "scorer"}
            ).json()
            bound = client.post(
                base + f"/agents/{aid}/credentials",
                headers=owner,
                json={"key_id": key["key_id"]},
            )
            assert bound.status_code == 201, bound.text
            agents.append((aid, {"Authorization": "Bearer " + key["api_key"]}))
        with db.begin() as conn:
            stamp = datetime.now(timezone.utc) - timedelta(minutes=2)
            seed = [
                dict(
                    decision_row(tid, sid, stamp, "PROPOSE"),
                    epoch=1,
                    partition_agent_id=agents[0][0],
                    category=category,
                    action=actions[0],
                    cold_action=actions[0],
                )
                for _ in range(30)
            ]
            conn.execute(insert(decisions), seed)
            conn.execute(
                insert(observations),
                [
                    dict(
                        id=uid(),
                        receipt_id=d["receipt_id"],
                        evidence_id="final",
                        epoch=1,
                        evidence_hash="hash",
                        observed_at=stamp,
                        verified_at=stamp,
                        oracle_version="fixture",
                        verdict="CONFIRM",
                        executed_action=actions[0],
                        resolved_action=actions[0],
                        response={},
                    )
                    for d in seed
                ],
            )

        def issue(idx: int) -> dict:
            aid, key = agents[idx]
            payload = {
                "agent_id": aid,
                "category": category,
                "entity_id": (root, peer)[idx],
                "reference": {"reference_id": "pilot"},
            }
            response = client.post(
                base + "/score", headers={**key, "Idempotency-Key": uid()}, json=payload
            )
            assert response.status_code == 201, response.text
            return response.json()

        with ThreadPoolExecutor(2) as pool:
            a, b = list(pool.map(issue, (0, 1)))
        assert a["tier"] != "ACT" and b["tier"] != "ACT"
        stamp = datetime.now(timezone.utc)
        evidence_id = uid()
        state.evidence[(tid, UUID(a["receipt_id"]), evidence_id)] = TrustedEvidence(
            tid,
            UUID(a["receipt_id"]),
            "pilot",
            evidence_id,
            stamp,
            "success",
            actions[0],
        )
        evidence = dict(
            receipt_id=a["receipt_id"],
            evidence_id=evidence_id,
            observed_at=stamp.isoformat(),
            executed_action=actions[0],
        )
        with ThreadPoolExecutor(2) as pool:
            verifying = pool.submit(
                client.post, base + "/verify", headers=owner, json=evidence
            )
            cold_peer = pool.submit(issue, 1).result()
            verified = verifying.result()
        assert verified.status_code == 200 and verified.json()["learned"], verified.text
        repeated = client.post(base + "/verify", headers=owner, json=evidence)
        assert repeated.status_code == 200 and repeated.json() == verified.json()
        with ThreadPoolExecutor(2) as pool:
            assert client.portal is not None
            portal = client.portal

            async def poll_once(*args: Any) -> int:
                return await dream_tick(state.store, worker_id="pilot")

            def run_worker() -> int:
                return portal.call(poll_once)

            worker = pool.submit(run_worker)
            racing_peer = pool.submit(issue, 1).result()
            assert worker.result() == 1
        with db.connect() as conn:
            inherited = conn.scalar(
                select(entity_dependencies.c.source_id).where(
                    entity_dependencies.c.receipt_id == racing_peer["receipt_id"],
                    entity_dependencies.c.source_id == root,
                )
            )
        independent = {b["receipt_id"], cold_peer["receipt_id"]}
        if inherited is None:
            independent.add(racing_peer["receipt_id"])
        with db.connect() as conn:
            assert (
                open_sealed(
                    conn.scalar(select(entities.c.state).where(entities.c.id == peer)),
                    tid,
                    "entity.state",
                )["derived"]
                == 1
            )
            revisions = dict(
                conn.execute(
                    select(
                        partitions.parts.c.agent_id, partitions.parts.c.scorer_revision
                    ).where(partitions.parts.c.tenant_id == tid)
                )
                .tuples()
                .all()
            )
            assert revisions == {agents[0][0]: 1, agents[1][0]: 0}
            assert conn.scalar(select(spaces.c.revision).where(spaces.c.id == sid)) == 0
        timings: dict[str, list[float]] = {"score": [], "report": []}
        for _ in range(12):
            t = perf_counter()
            learned_context = issue(1)
            assert (
                learned_context["ranked"] != b["ranked"]
                and learned_context["action"] == actions[1]
            )
            timings["score"].append(1000 * (perf_counter() - t))
            t = perf_counter()
            report = client.get(f"/v1/tenants/{tid}/automation-report", headers=owner)
            assert report.status_code == 200, report.text
            timings["report"].append(1000 * (perf_counter() - t))
        for label, ms in timings.items():
            print(
                f"PILOT {db.dialect.name} {relationship} {label} p50/p95/p99 ms {np.percentile(ms,[50,95,99]).round(2)}"
            )
        scoped = client.patch(
            base + f"/agents/{agents[1][0]}",
            headers=owner,
            json={
                "expected_revision": 1,
                "allowed_entity_types": [target],
                "read_fields": sorted(fields[target]),
            },
        )
        assert scoped.status_code == 200, scoped.text
        restricted = client.post(
            base + "/score",
            headers={**agents[1][1], "Idempotency-Key": uid()},
            json={
                "agent_id": agents[1][0],
                "entity_id": peer,
                "category": category,
                "reference": {"reference_id": "masked"},
            },
        )
        assert restricted.status_code == 403, restricted.text
        if db.dialect.name == "postgresql":
            erased = client.delete(f"/v1/entities/{root}", headers=owner)
            assert erased.status_code == 204, erased.text
            with db.connect() as conn:
                assert (
                    set(
                        conn.scalars(
                            select(decisions.c.receipt_id).where(
                                decisions.c.entity_id == peer
                            )
                        )
                    )
                    == independent
                )
            portal.call(state.store.purge_tenant, tid)
            with db.connect() as conn:
                assert (
                    conn.scalar(
                        select(partitions.parts.c.id).where(
                            partitions.parts.c.tenant_id == tid
                        )
                    )
                    is None
                )
            return
        # Restore only the product snapshot; the independent erasure journal remains current.
        db_path = Path(str(make_url(migrated_url).database))
        backup = db_path.with_name("pre_erase.db")
        with closing(sqlite3.connect(db_path)) as original, closing(
            sqlite3.connect(backup)
        ) as copy:
            original.backup(copy)
        prior_issued = report.json()["tenant_totals"]["issued"]
        erased = client.delete(f"/v1/entities/{root}", headers=owner)
        assert erased.status_code == 204, erased.text
        restored = PostgresStore(
            "sqlite:///" + backup.as_posix(), settings=state.settings
        )

        async def rehearse() -> None:
            try:
                assert await run_queue(restored, replay=True) == 0
                async with restored.sessions() as s:
                    assert (
                        await s.scalar(
                            select(entities.c.id).where(entities.c.id == root)
                        )
                        is None
                    )
                    remaining = open_sealed(
                        await s.scalar(
                            select(entities.c.state).where(entities.c.id == peer)
                        ),
                        tid,
                        "entity.state",
                    )
                    assert "derived" not in remaining
                    # B's pre-propagation receipt survives; its subsequent derived receipts are purged.
                    assert (
                        set(
                            await s.scalars(
                                select(decisions.c.receipt_id).where(
                                    decisions.c.entity_id == peer
                                )
                            )
                        )
                        == independent
                    )
                    from jm_hosted.conservation.schema import days

                    assert (
                        await s.scalar(
                            select(days.c.issued).where(days.c.tenant_id == tid)
                        )
                        == prior_issued
                    )
            finally:
                await restored.close()

        asyncio.run(rehearse())
    finally:
        db.dispose()


def round_trip(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from jm_hosted.conservation.schema import days, policy
    from jm_hosted.db.models import tenants

    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    db = create_engine(url)
    try:
        command.downgrade(cfg, "023")
        command.upgrade(cfg, "028")
        tid, sid = uid(), uid()
        stamp = datetime.now(timezone.utc)
        legacy = decision_row(tid, sid, stamp, "ACT")
        with db.begin() as conn:
            conn.execute(insert(tenants).values(id=tid, email=tid + "@example.test"))
            conn.execute(
                insert(spaces).values(
                    id=sid,
                    tenant_id=tid,
                    name="cutover",
                    config={},
                    shape=[1, 1, 1],
                    tensor=[0.5],
                    tensor_cold=[0.5],
                    engine_version="test",
                )
            )
            conn.execute(insert(decisions).values(**legacy))
        for _ in range(2):
            command.upgrade(cfg, "029")
            assert inspect(db).has_table("tenant_conservation")
            with db.connect() as conn:
                assert conn.execute(
                    select(days.c.issued, days.c.act_authorized).filter_by(
                        tenant_id=tid, utc_day=stamp.date()
                    )
                ).one() == (1, 1)
                first_day = conn.scalar(select(policy.c.first_complete_day).filter_by(tenant_id=tid))
                assert first_day is not None and first_day > stamp.date()
            command.downgrade(cfg, "023")
            assert not inspect(db).has_table("agent_registry")
            with db.connect() as conn:
                assert (
                    conn.scalar(
                        select(decisions.c.receipt_id).filter_by(
                            receipt_id=legacy["receipt_id"]
                        )
                    )
                    == legacy["receipt_id"]
                )
        command.upgrade(cfg, "head")
    finally:
        db.dispose()


def test_sqlite_rehearsal(migrated_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    round_trip(migrated_url, monkeypatch)


def test_pg_rehearsal(pg_schema: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    url = (
        make_url(pg_schema.url)
        .set(drivername="postgresql+psycopg2")
        .update_query_dict({"options": "-csearch_path=" + pg_schema.schema})
    )
    round_trip(url.render_as_string(hide_password=False), monkeypatch)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "targets,num_rules", [(0, 1), (1, 1), (4, 1), (5, 1), (10, 1), (10, 10)]
)
async def test_contended_cost(
    pg_schema: Any, api_environment: None, targets: int, num_rules: int
) -> None:
    store = pg_schema.store()
    samples = []
    drains = []
    full_pairs: list[list[float]] = []
    trips = []
    lock_wait = []
    lock_hold = []
    commits = []
    pool_peaks = []
    query_stats: dict[str, float] = {}

    def before(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if not query_stats:
            return
        query_stats["trips"] += 1
        query_stats["pool"] = max(
            query_stats["pool"], store.engine.sync_engine.pool.checkedout()
        )
        if "FOR UPDATE" in statement or "advisory_xact_lock" in statement:
            query_stats["locking"] = perf_counter()

    def after(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        start = query_stats.pop("locking", 0)
        if start:
            query_stats["lock_sql"] += 1000 * (perf_counter() - start)
            query_stats.setdefault("first_lock", perf_counter())

    event.listen(store.engine.sync_engine, "before_cursor_execute", before)
    event.listen(store.engine.sync_engine, "after_cursor_execute", after)
    try:
        for _ in range(5):
            graph = Graph(store.sessions)
            fields = {kind: set(names) for kind, names in FIELDS.items()}
            async with store.sessions.begin() as s:
                await graph.seed(
                    s, targets if num_rules == 1 else 0, rule_type="increment", delta=1
                )
                if num_rules > 1:
                    await s.execute(
                        delete(rules).where(rules.c.space_id == graph.space)
                    )
                    # Two parent edges followed by eight terminal members: ten distinct targets at depth three.
                    fields["project"].update({"first", "second"})
                    start = graph.root
                    for previous, following in (
                        ("value", "first"),
                        ("first", "second"),
                    ):
                        mid = uid()
                        await graph.entity(s, "project", mid)
                        await s.execute(
                            insert(entity_links).values(
                                id=uid(),
                                tenant_id=graph.tenant,
                                source_entity_id=start,
                                target_entity_id=mid,
                                link_type="parent",
                            )
                        )
                        rule = Rule(
                            trigger_entity_type="project",
                            trigger_field=previous,
                            direction="out",
                            target_relationship="parent",
                            target_type="project",
                            target_field=following,
                            rule_type="copy",
                            overflow="first_n",
                        )
                        await install(
                            s,
                            graph.tenant,
                            graph.space,
                            "owner",
                            RuleWrite(definition=rule),
                            fields,
                        )
                        start = mid
                    for _leaf in range(8):
                        leaf = uid()
                        await graph.entity(s, "person", leaf)
                        await graph.edge(s, start, leaf)
                    for _rule in range(13):
                        terminal = Rule(
                            trigger_entity_type="project",
                            trigger_field="second",
                            direction="out",
                            target_relationship="member",
                            target_type="person",
                            target_field="derived",
                            rule_type="increment",
                            delta=1,
                            overflow="first_n",
                        )
                        await install(
                            s,
                            graph.tenant,
                            graph.space,
                            "owner",
                            RuleWrite(definition=terminal),
                            fields,
                        )
                for ident, kind in await s.execute(
                    select(entities.c.id, entities.c.entity_type).where(
                        entities.c.space_id == graph.space
                    )
                ):
                    data = {"padding": "x" * 65410}
                    if kind == "project":
                        data["value"] = "7"
                    await s.execute(
                        update(entities)
                        .where(entities.c.id == ident)
                        .values(state=seal(data, graph.tenant, "entity.state"))
                    )

            async def measure(enabled: bool) -> float:
                ready = asyncio.Event()

                async def contender() -> None:
                    async with store.sessions.begin() as s:
                        await s.scalar(
                            select(spaces.c.id)
                            .where(spaces.c.id == graph.space)
                            .with_for_update()
                        )
                        ready.set()
                        await asyncio.sleep(0.004)

                racer = asyncio.create_task(contender())
                await ready.wait()
                started = perf_counter()
                if enabled:
                    query_stats.update(trips=0, lock_sql=0, pool=0)
                try:
                    async with store.sessions.begin() as s:
                        await s.scalar(
                            select(spaces.c.id)
                            .where(spaces.c.id == graph.space)
                            .with_for_update()
                        )
                        if enabled:
                            await engine.on_final(
                                s,
                                graph.tenant,
                                graph.space,
                                graph.receipt,
                                graph.event,
                                {"value": 1},
                                fields,
                                estimated_ms=10,
                            )
                        before_commit = perf_counter()
                    if enabled:
                        trips.append(query_stats["trips"])
                        lock_wait.append(query_stats["lock_sql"])
                        lock_hold.append(
                            1000 * (perf_counter() - query_stats["first_lock"])
                        )
                        commits.append(1000 * (perf_counter() - before_commit))
                        pool_peaks.append(query_stats["pool"])
                        query_stats.clear()
                finally:
                    await racer
                return 1000 * (perf_counter() - started)

            baseline = await measure(False)
            samples.append(await measure(True) - baseline)
            t = perf_counter()
            for _page in range(12):
                async with store.sessions.begin() as s:
                    lease = await claim(s, "bench")
                if not lease:
                    break
                async with store.sessions.begin() as s:
                    await process(s, *lease, fields)
            drains.append(1000 * (perf_counter() - t))
            async with store.sessions() as s:
                assert (
                    await s.scalar(
                        select(work.c.status).where(work.c.id == graph.event)
                    )
                    == "completed"
                )
                assert (
                    await s.scalar(
                        select(func.count())
                        .select_from(effects)
                        .where(
                            effects.c.event == graph.event,
                            effects.c.status == "applied",
                        )
                    )
                    == targets * num_rules
                )
                if num_rules > 1:
                    assert (
                        await s.scalar(
                            select(func.max(effects.c.depth)).where(
                                effects.c.event == graph.event
                            )
                        )
                        == 3
                    )
            full_pairs.append(
                await paired_verify(store, graph, fields, targets * num_rules)
            )
        full = np.asarray(full_pairs)
        print(
            f"VERIFY targets={targets} effects={targets*num_rules} p50/p95/p99 ms "
            f"off={np.percentile(full[:,0],[50,95,99]).round(2)} on={np.percentile(full[:,1],[50,95,99]).round(2)} "
            f"increment={np.percentile(full[:,1]-full[:,0],[50,95,99]).round(2)}"
        )
        print(
            f"COST targets={targets} effects={targets*num_rules} hook increment p50/p95/p99 ms "
            f"{np.percentile(samples,[50,95,99]).round(2)} immediate drain p95 ms {np.percentile(drains,95):.2f} "
            f"foreground statements {max(trips):.0f} lock-SQL/hold/commit p95 ms "
            f"{[round(float(np.percentile(values,95)),2) for values in (lock_wait,lock_hold,commits)]} peak pool {max(pool_peaks):.0f}"
        )
    finally:
        await store.engine.dispose()


async def paired_verify(
    store: PostgresStore,
    graph: Graph,
    fields: dict[str, set[str]],
    expected_effects: int,
) -> list[float]:
    """Compare matched receipts through the production verification transaction, including commit."""
    fields["project"].add("resolved_action")
    async with store.sessions.begin() as s:
        config = SpaceCreate(
            name="benchmark",
            categories=["routine"],
            actions=["do", "wait"],
            factors=["age"],
            oracle_policy="fixture",
        )
        await s.execute(
            update(spaces)
            .where(spaces.c.id == graph.space)
            .values(config=config.model_dump(mode="json"))
        )
        prior = (
            (
                await s.execute(
                    select(rules).where(
                        rules.c.space_id == graph.space,
                        rules.c.source_field == "value",
                        rules.c.enabled.is_(True),
                    )
                )
            )
            .mappings()
            .one()
        )
        definition = engine.decode_rule(prior).model_copy(
            update={"trigger_field": "resolved_action"}
        )
        await install(
            s,
            graph.tenant,
            graph.space,
            "owner",
            RuleWrite(
                definition=definition,
                id=UUID(prior["id"]),
                prior_version=prior["version"],
            ),
            fields,
        )
        rows = [
            dict(
                decision_row(
                    graph.tenant, graph.space, datetime.now(timezone.utc), "SHADOW"
                ),
                entity_id=graph.root,
                epoch=0,
                score_response={"confidence": 0.9, "tier": "SHADOW"},
            )
            for _ in range(2)
        ]
        await s.execute(insert(decisions), rows)
    times = []
    for enabled, row in zip((False, True), rows):
        receipt = UUID(row["receipt_id"])
        observed = datetime.now(timezone.utc)
        evidence = TrustedEvidence(
            graph.tenant, receipt, row["reference_id"], uid(), observed, "success", "do"
        )
        payload = VerifyIn(
            receipt_id=receipt,
            evidence_id=evidence.evidence_id,
            observed_at=observed,
            executed_action="do",
        )
        settings = Settings().model_copy(
            update={
                "jm_v3_propagation": enabled,
                "jm_v3_propagation_fields": {graph.space: fields},
            }
        )
        state = SimpleNamespace(
            settings=settings,
            drift_detectors={},
            evidence={(graph.tenant, receipt, evidence.evidence_id): evidence},
            regime_detector=RegimeDetector(),
            qualification_engine=QualificationEngine(),
            regime_closed=set(),
            regime_notifications=[],
        )
        request: Request = Request(
            {"type": "http", "app": SimpleNamespace(state=state), "headers": []}
        )
        ready = asyncio.Event()

        async def rival() -> None:
            async with store.sessions.begin() as s:
                await s.scalar(
                    select(spaces.c.id)
                    .where(spaces.c.id == graph.space)
                    .with_for_update()
                )
                ready.set()
                await asyncio.sleep(0.004)

        rival_task = asyncio.create_task(rival())
        try:
            await ready.wait()
            t = perf_counter()
            result = await verify(
                store, graph.tenant, UUID(graph.space), payload, request
            )
            times.append(1000 * (perf_counter() - t))
            assert result.verdict == "CONFIRM"
        finally:
            await rival_task
    async with store.sessions() as s:
        assert (
            await s.scalar(
                select(work.c.id).where(work.c.receipt_id == rows[0]["receipt_id"])
            )
            is None
        )
        job = (
            await s.execute(
                select(work.c.id, work.c.status).where(
                    work.c.receipt_id == rows[1]["receipt_id"]
                )
            )
        ).one()
        assert job.status == ("queued" if expected_effects else "completed")
    for _page in range(12):
        async with store.sessions.begin() as s:
            lease = await claim(s, "verify-bench")
        if lease is None:
            break
        async with store.sessions.begin() as s:
            await process(s, *lease, fields)
    async with store.sessions() as s:
        assert (
            await s.scalar(
                select(func.count())
                .select_from(effects)
                .where(effects.c.event == job.id, effects.c.status == "applied")
            )
            == expected_effects
        )
    return times


@pytest.mark.asyncio
async def test_dream_leases_fair_across_replicas(
    pg_schema: Any, api_environment: None
) -> None:
    store = pg_schema.store()
    now = datetime.now(timezone.utc)
    try:
        groups = []
        async with store.sessions.begin() as s:
            for backlog in (20, 1, 1):
                graph = Graph(store.sessions)
                await graph.seed(s, 0)
                rule = await create_rule(
                    s,
                    tenant_id=graph.tenant,
                    space_id=graph.space,
                    name="pilot",
                    rule_type="recompute",
                    definition={"fields": ["state.age"]},
                )
                for epoch in range(backlog):
                    await enqueue_run(
                        s,
                        tenant_id=graph.tenant,
                        space_id=graph.space,
                        rule=rule,
                        epoch=epoch,
                        trigger="manual",
                        now=now - timedelta(seconds=backlog),
                    )
                groups.append(graph.tenant)

        async def replica(name: str, stamp: datetime) -> list[dict]:
            async with store.sessions.begin() as s:
                return await claim_runs(s, worker_id=name, now=stamp)

        batches = await asyncio.gather(replica("first", now), replica("second", now))
        seen = [r["tenant_id"] for batch in batches for r in batch]
        # A competing replica may skip locked candidates. A subsequent poll serves the remaining tenant.
        seen.extend(r["tenant_id"] for r in await replica("second", now))
        assert sorted(seen) == sorted(groups)
        reclaimed = await replica("replacement", now + timedelta(seconds=46))
        assert reclaimed and all(r["attempts"] in (1, 2) for r in reclaimed)
    finally:
        await store.engine.dispose()
