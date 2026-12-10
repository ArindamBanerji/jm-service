"""Capture the demo preset with the real hosted scorer and gate, without network access."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, get_args
from uuid import NAMESPACE_URL, uuid5
import json

from jm_hosted.models import SpaceCreate
from jm_hosted.scoring.gate import Issuance, category_gate
from jm_hosted.scoring.oracle import Decision, TrustedEvidence, adjudicate
from jm_hosted.scoring.scorer_wrapper import build_scorer, score_factors, vector

from experiments.cdk.appointment_contract import FACTORS, SERVICES, repair_type_value
from experiments.cdk.live_adapter import ACTIONS, Dealer

PRESET = dict(zip(FACTORS, (0.7, 0.4, repair_type_value(SERVICES[0]), 0.6, 0.3, 0.85)))
STAMP = datetime(2026, 1, 1, tzinfo=timezone.utc)


def capture(dealer: str, service: str) -> dict[str, Any]:
    category = dealer + "__" + service
    config = SpaceCreate(
        name="cdk-replay",
        categories=[category],
        actions=list(ACTIONS),
        factors=list(FACTORS),
        oracle_policy="cdk-attendance",
    )
    scorer = build_scorer(config)
    factors = vector(config, {**PRESET, "repair_order_type": repair_type_value(service)})
    # Start immediately before the minimum gate count, or on a thin rural history.
    count = 4 if dealer == "rural_chevy" else 19
    issued = [
        Issuance(uuid5(NAMESPACE_URL, f"cdk/{category}/{i}"), category, STAMP + timedelta(minutes=i))
        for i in range(count + 1)
    ]
    finals = {item.receipt_id: "CONFIRM" for item in issued[:-1]}
    ranked = score_factors(scorer, factors, 0)
    best = ranked[0]
    latest = issued[-1]
    decision = Decision(
        "demo",
        uuid5(NAMESPACE_URL, category),
        latest.receipt_id,
        "preset",
        latest.scored_at,
        category,
        tuple(factors),
        best.action,
        best.action,
        best.probability,
    )
    out: dict[str, Any] = {
        "history": count,
        "score": {
            "receipt_id": str(latest.receipt_id),
            "action": best.action,
            "confidence": best.probability,
            "ranked": [r.model_dump() for r in ranked],
            "revision": 0,
        },
    }
    for outcome in ("no_show", "show"):
        observed = latest.scored_at + timedelta(hours=1)
        evidence = TrustedEvidence(
            "demo",
            latest.receipt_id,
            "preset",
            "attendance",
            observed,
            "success" if outcome == "show" else "ambiguous",
            best.action if outcome == "show" else None,
        )
        verdict, resolved = adjudicate(decision, evidence, best.action, observed)
        current = dict(finals)
        if verdict != "NO_LABEL":
            current[latest.receipt_id] = verdict
        gate = category_gate(category, issued, current)
        learned = gate.status == "OPEN" and verdict != "NO_LABEL"
        ai, fi = ACTIONS.index(best.action), FACTORS.index("prior_show_rate")
        before = float(scorer.mu[0, ai, fi])
        if learned:
            scorer.update(
                factors,
                category_index=0,
                action_index=ai,
                correct=verdict == "CONFIRM",
                gt_action_index=ACTIONS.index(resolved) if resolved else None,
                confidence=best.probability,
            )
        out[outcome] = dict(
            verdict=verdict,
            learned=learned,
            gate=gate.status,
            before=before,
            after=float(scorer.mu[0, ai, fi]),
            revision=int(learned),
        )
    return out


def main() -> None:
    cases = {
        dealer + "__" + service: capture(dealer, service)
        for dealer in get_args(Dealer)
        for service in SERVICES
    }
    target = Path(__file__).parent / "frontend/src/data/appointment_replay.json"
    target.write_text(json.dumps(dict(factors=PRESET, services={s: repair_type_value(s) for s in SERVICES}, cases=cases), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
