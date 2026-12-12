"""Shared attendance-axis and chronological training helpers for CDK-D02."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .contracts import (
    ACTIONS,
    FACTORS,
    Appointment,
    Evidence,
    Policy,
    RepairOutcome,
    Scope,
)
from .engine import Arm


ATTENDANCE_ACTIONS = ACTIONS["attendance"]
ATTENDANCE_FACTORS = FACTORS["attendance"]


def train_arm(
    cases: Sequence[Appointment],
    outcomes: Mapping[str, RepairOutcome],
    oracle_actions: Mapping[str, str],
    scope: Scope,
    policy: Policy = Policy(),
) -> Arm:
    """Train one attendance arm without allowing future evidence to leak."""
    if scope.kind != "attendance":
        raise ValueError("attendance training requires an attendance scope")
    by_id = {case.id: case for case in cases}
    if (
        len(by_id) != len(cases)
        or set(outcomes) - set(by_id)
        or set(oracle_actions) - set(by_id)
    ):
        raise ValueError("attendance cases, outcomes and oracle actions must share IDs")
    arm = Arm(scope, policy=policy)
    receipts = {}
    events = [(case.issued_at, 0, case.id) for case in cases]
    events.extend(
        (outcome.observed_at, 1, case_id) for case_id, outcome in outcomes.items()
    )
    for _, kind, case_id in sorted(events):
        case = by_id[case_id]
        if kind == 0:
            receipts[case_id] = arm.issue(case)
            continue
        receipt = receipts[case_id]
        action = oracle_actions[case_id]
        arm.observe(
            receipt,
            action,
            Evidence(
                receipt_id=receipt.id,
                outcome=outcomes[case_id],
                supported_action=action,
                oracle_action=action,
            ),
        )
    return arm
