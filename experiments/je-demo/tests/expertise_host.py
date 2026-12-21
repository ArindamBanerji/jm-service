"""Loopback-only pilot for the product browser tests and demonstration evidence."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import uuid4, uuid5, NAMESPACE_URL
import json
import sys

import httpx
from fastapi import FastAPI

from demo_host import serve
from jm_hosted.storage.flows import engine_version
from jm_hosted.timing import server_now


@contextmanager
def workspace() -> Iterator[dict[str, str]]:
    apps: list[FastAPI] = []
    with serve(app_ready=apps.append) as (origin, key), httpx.Client(
        base_url=origin + "/jm/v1/", headers={"X-API-Key": key}, timeout=30
    ) as c:

        def post(path: str, data: dict[str, Any]) -> dict[str, Any]:
            r = c.post(path, json=data, headers={"Idempotency-Key": str(uuid4())})
            r.raise_for_status()
            return dict(r.json())

        space = post(
            "spaces",
            dict(
                name="Case review pilot",
                categories=["Claims"],
                actions=["Review", "Escalate"],
                factors=["risk"],
                prior=[0, 1],
                oracle_policy="fixture",
            ),
        )
        sid = space["id"]
        base = "spaces/" + sid

        def enroll(label: str) -> str:
            return str(
                post(
                    "entities",
                    dict(space_id=sid, entity_type="person", display_name=label),
                )["id"]
            )

        cold, control = enroll("New adjuster"), enroll("Established adjuster")
        source, calibration = str(uuid4()), str(uuid4())
        cfg = space["config"]
        apps[0].state.settings.jm_expertise_calibrations[calibration] = dict(
            tenant="tenant-a",
            space_id=sid,
            scorer_revision=0,
            engine=engine_version("profile"),
            prototypes_per_category=cfg["prototypes_per_category"],
            categories=cfg["categories"],
            actions=cfg["actions"],
            factors=cfg["factors"],
            source_kind="case_note",
            formats=["structured"],
            extractor="deterministic-v1",
            version="local-fixture",
            radius={"Claims": 10},
            confidence={"ratio": 0.92},
        )
        key_id = str(uuid5(NAMESPACE_URL, "jm-fixture-owner:tenant-a"))
        c.put(
            base + "/expertise/policy",
            json=dict(
                enabled=True,
                graduation_threshold=5,
                trusted_key_ids=[key_id],
                calibration_id=calibration,
                source_refs=[source],
            ),
        ).raise_for_status()
        for eid, count in ((control, 5), (cold, 4)):
            for i in range(count + 1):
                scored = post(
                    base + "/score",
                    dict(
                        reference={
                            "reference_id": ("control" if eid == control else "cold")
                            + "-case"
                        },
                        category="Claims",
                        entity_id=eid,
                        factors={"risk": 0.3},
                    ),
                )
                if i < count:
                    post(
                        base + "/verify",
                        dict(
                            receipt_id=scored["receipt_id"],
                            executed_action=scored["action"],
                            evidence_id=f"case-{i}",
                            observed_at=server_now().isoformat(),
                        ),
                    )
            if eid == cold:
                last = scored
        report = post(
            base + "/expertise/scan",
            dict(
                source_ref=source,
                source_version=1,
                source_kind="case_note",
                input={
                    "kind": "structured",
                    "rows": [
                        dict(
                            category="Claims",
                            entity_id=eid,
                            values={"risk": {"value": 0.7, "unit": "ratio"}},
                        )
                        for eid in (cold, control, cold)
                    ],
                },
            ),
        )
        hint = post(
            base + "/expertise/ingest",
            dict(
                scan_id=report["scan_id"],
                candidate_id=report["items"][0]["candidate_id"],
            ),
        )
        yield dict(
            origin=origin,
            key=key,
            sid=sid,
            cold=cold,
            control=control,
            scan=report["scan_id"],
            receipt=hint["receipt_id"],
            primary=last["receipt_id"],
            action=last["action"],
        )


if __name__ == "__main__":
    with workspace() as data:
        print(json.dumps(data), flush=True)
        sys.stdin.readline()
