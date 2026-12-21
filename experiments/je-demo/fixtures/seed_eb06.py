"""Seed and verify the EB06 Enterprise Brain scenario."""
from __future__ import annotations

import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.common import Data, Scenario, require, seed_cli


def baseline_window(case: Scenario) -> str:
    agents = case.data["agents"]
    latest = []
    for agent in agents.values():
        detail = case.api.call("GET", case.path("dispatch", "cohorts/" + agent))
        require(detail["decision_count"] == detail["verified_count"] == 100,
                "Expected exactly 100 verified baseline receipts per rep; restart a partial seed.")
        latest.append(max(datetime.fromisoformat(w["window_end"]) for w in detail["timeline"] if w["decision_count"]))
    return (max(latest) + timedelta(days=1, seconds=1)).isoformat()


def seed(case: Scenario, phase: str = "full") -> Data:
    case.prepare(resume=phase == "recent")
    rows = case.data["decisions"]
    for period in ("baseline", "recent"):
        if period == "baseline" and phase == "recent":
            continue
        if period == "recent":
            ready = baseline_window(case)
            case.report["baseline_ready_at"] = ready
            case.gates("after_baseline")
            if phase == "baseline":
                return case.seed_ids()
            require(datetime.now(timezone.utc) >= datetime.fromisoformat(ready),
                    f"Baseline receipts need to age. Resume with --dispatch-phase recent after {ready}.")
        selected = [r for r in rows if r["phase"] == period]
        # Independent receipts share a connection pool. Complete each phase before inspecting its cohort window.
        with ThreadPoolExecutor(max_workers=6) as pool:
            pairs = list(zip(selected, pool.map(case.decide, selected), strict=True))
        # Learn revisions follow the server's verify order even when replies arrive out of order.
        for row, pair in sorted(pairs, key=lambda item: item[1][1]["revision"]):
            case.record(row, pair)
    case.gates("seeded")
    inspect_cohorts(case)
    return case.seed_ids()


def inspect_cohorts(case: Scenario) -> None:
    cohorts = case.api.call("GET", case.path("dispatch", "cohorts"))["cohorts"]
    by_id = {c["group_key"]: c for c in cohorts}
    agents = case.data["agents"]
    require(set(by_id) == set(agents.values()) and all(c["decision_count"] == c["verified_count"] == 200 for c in cohorts),
            "Dispatch has missing, duplicated, or unattributed receipts.")
    for rep, agent in agents.items():
        actual = by_id[agent]["accuracy"]
        require(actual == .80 if rep == "rep_003" else .85 <= actual <= .90, "Unexpected accuracy for " + rep)
    alerts = case.api.call("GET", case.path("dispatch", "cohorts/alerts"))["alerts"]
    drops = [a for a in alerts if a["alert_type"] == "accuracy_drop"]
    require(drops and all(a["agent_id"] == agents["rep_003"] for a in drops) and
            any(a["baseline_value"] == .90 and a["current_value"] == .70 for a in drops),
            "The cohort API did not return the expected isolated 90% to 70% regression.")
    case.report.update(cohorts={rep: by_id[uid] for rep, uid in agents.items()}, cohort_alerts=drops,
                       aggregate_accuracy=sum(c["accuracy"] * c["verified_count"] for c in cohorts) / 1000)


def workflow(case: Scenario) -> None:
    inspect_cohorts(case)
    case.gates("after_alert")


if __name__ == "__main__":
    sys.exit(seed_cli("eb06", seed))
