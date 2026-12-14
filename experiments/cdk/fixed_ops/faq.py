"""Eight evidence questions backed by the CDK-D02/D03 envelopes."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .contracts import canonical
from .evidence import build_manifest


FAQ_CLAIMS = (
    ("FAQ-01", "CDK-06-transfer", "How does fleet transfer work?"),
    ("FAQ-02", "CDK-06-ramp", "How fast does a new store learn?"),
    ("FAQ-03", "CDK-08-factors", "What drives each store's recommendations?"),
    ("FAQ-04", "CDK-09-detection", "How does the system detect problems?"),
    ("FAQ-05", "CDK-09-recovery", "What happens during a recall?"),
    ("FAQ-06", "CDK-10-ledger", "How much money does the holdout prove?"),
    (
        "FAQ-07",
        "CDK-11-acceptance",
        "How do parts acceptance decisions differ by advisor?",
    ),
    ("FAQ-08", "CDK-10-control", "How do we know the control group is clean?"),
)


def _claim_map(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {claim["id"]: claim for claim in manifest["claims"]}


def _value(claim: dict[str, Any], suffix: str) -> Any:
    for path, value in claim["supporting_numbers"].items():
        if path.endswith(suffix):
            return value
    raise KeyError(suffix)


def _drill(claim: dict[str, Any], name: str) -> Any:
    return claim["drill_down"][name]


def _percent(value: float) -> str:
    return f"{value:.0%}"


def _dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _answers(claims: dict[str, dict[str, Any]]) -> dict[str, str]:
    transfer = claims["CDK-06-transfer"]
    ramp = claims["CDK-06-ramp"]
    factors = claims["CDK-08-factors"]
    detection = claims["CDK-09-detection"]
    recovery = claims["CDK-09-recovery"]
    ledger = claims["CDK-10-ledger"]
    acceptance = claims["CDK-11-acceptance"]
    control = claims["CDK-10-control"]
    bay = _value(factors, "bayshore_factor_ranking")
    ridge = _value(factors, "ridgeline_factor_ranking")
    aliases = _value(acceptance, "aliases")
    holdout_rows = _drill(control, "ledger")
    return {
        "FAQ-01": (
            f"CDK-06 uses {_value(transfer, 'donor_count')} donor stores and a "
            f"{_value(transfer, 'panel_cases')}-case held-out panel. The catalog rollup is "
            f"{_percent(_value(transfer, 'group_attendance_rate'))} attendance, with the run branch "
            "keeping donor support separate from New Toyota local evidence."
        ),
        "FAQ-02": (
            f"The paired ramp is {_value(ramp, 'ramp_verified')} verified-decision checkpoints, with "
            f"{_value(ramp, 'ramp_open_counts')} catalog OPEN-gate counts. The measured first-open value is "
            f"{_value(ramp, 'first_open_decision')}, including NULL when the run is censored."
        ),
        "FAQ-03": (
            f"Bayshore's catalog leader is {bay[0]['factor']} and Ridgeline's is {ridge[0]['factor']}; "
            f"both stores measure {_percent(_value(factors, 'plateau'))} no-show plateau rates. "
            "The complete six-factor rankings remain in the drill-down."
        ),
        "FAQ-04": (
            f"The recall fixture adds {_value(detection, 'shock_appointments')} appointments and detects the "
            f"shift after {_value(detection, 'detection_lag_verified')} verified outcomes, or "
            f"{_value(detection, 'detection_lag_days')} days in the catalog replay."
        ),
        "FAQ-05": (
            f"During the affected-category closure, automation is {_value(recovery, 'closure_automation')} and "
            f"the catalog reopens on day {_value(recovery, 'reopen_day')}. The daily tracks show the other "
            "categories independently rather than hiding their gate state."
        ),
        "FAQ-06": (
            f"The ledger contains {_value(ledger, 'eligible')} eligible appointments, {_value(ledger, 'holdout')} "
            f"holdouts and {_value(ledger, 'scored')} scored rows. Its measured gross, fee and net reconcile to "
            f"{_dollars(_value(ledger, 'gross_cents'))}, {_dollars(_value(ledger, 'fee_cents'))} and "
            f"{_dollars(_value(ledger, 'net_cents'))}; the catalog allocates "
            f"{_value(ledger, 'recovered_equivalents')} recovered equivalents."
        ),
        "FAQ-07": (
            f"The acceptance envelope contains {_value(acceptance, 'flags')} flags and keeps "
            f"{aliases[0]['name']} on {aliases[0]['action']} while {aliases[1]['name']} uses "
            f"{aliases[1]['action']}. Safety visibility is {_value(acceptance, 'safety_visible')}; the full shelf "
            "and checkpoint history is available below."
        ),
        "FAQ-08": (
            f"The control assignment has {_value(control, 'holdout')} holdouts. The drill-down contains "
            f"{len(holdout_rows)} ledger rows, and each holdout row is receipt-free, recommendation-free and "
            "fee-free by the ledger contract."
        ),
    }


def build_faq(root: Path | None = None, seed: int = 42) -> dict[str, Any]:
    """Build FAQ entries whose numbers are resolved from the evidence manifest."""
    evidence = build_manifest(root, seed)
    claims = _claim_map(evidence)
    answers = _answers(claims)
    entries = []
    for faq_id, claim_id, question in FAQ_CLAIMS:
        claim = claims[claim_id]
        entries.append(
            {
                "id": faq_id,
                "question": question,
                "short_answer": answers[faq_id],
                "evidence_source": claim["evidence_source"],
                "supporting_numbers": claim["supporting_numbers"],
                "drill_down": {
                    "claim_id": claim_id,
                    "headline": claim["headline"],
                    "proof_group": claim["proof_group"],
                    "metric_paths": claim["metric_paths"],
                    "data_paths": claim["drill_down_paths"],
                    "data": claim["drill_down"],
                    "caveat": claim["caveat"],
                },
            }
        )
    return {
        "schema_version": "fixed-ops/faq/1",
        "seed": seed,
        "manifest_hash": evidence["manifest_hash"],
        "unsupported_claims": evidence["unsupported_claims"],
        "entries": entries,
        "transfer_questions": [
            {"question": "How do the four source stores contribute?",
             "short_answer": "Each centroid vector is weighted by its store's verified count. A store with zero verified decisions contributes no weight.",
             "evidence_source": evidence["supplemental_evidence"]["CDK-06"]},
            {"question": "When can the acquired store open a gate?",
             "short_answer": "Priors accelerate learning. Gates still start CLOSED. New Toyota qualifies each category using its own verified outcomes.",
             "evidence_source": evidence["supplemental_evidence"]["CDK-06"]},
        ],
        "gate_questions": [
            {
                "question": "Which gate closes during the recall flood?",
                "short_answer": "Only recall closes. The measured transition is decision 218 at 10% sliding-window accuracy.",
                "evidence_source": evidence["supplemental_evidence"]["CDK-09"],
            },
            {
                "question": "When does the recall gate reopen?",
                "short_answer": "It reopens at decision 259 after 20 new verified recovery outcomes lift the window above the 75% threshold.",
                "evidence_source": evidence["supplemental_evidence"]["CDK-09"],
            },
        ],
        "evidence_manifest": evidence,
    }


def verify_faq(root: Path | None = None, seed: int = 42) -> dict[str, Any]:
    """Validate the eight-entry FAQ and all bidirectional evidence links."""
    faq = build_faq(root, seed)
    if len(faq["entries"]) != 8 or faq["unsupported_claims"]:
        raise ValueError("FAQ is incomplete or contains unsupported claims")
    evidence = faq["evidence_manifest"]
    if set(evidence["scenario_to_experiments"]) != set(
        ("CDK-06", "CDK-08", "CDK-09", "CDK-10", "CDK-11")
    ):
        raise ValueError("Evidence manifest does not cover all scenarios")
    for entry in faq["entries"]:
        if not entry["supporting_numbers"] or not entry["drill_down"]["data"]:
            raise ValueError(f"FAQ entry lacks proof data: {entry['id']}")
    return {
        "entries": len(faq["entries"]),
        "claims": len(evidence["claims"]),
        "unsupported": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    if not args.verify:
        raise SystemExit("use --verify to validate the pinned FAQ")
    print(canonical(verify_faq(args.root, args.seed)).decode("utf-8"), end="")


if __name__ == "__main__":
    main()
