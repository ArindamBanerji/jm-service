"""Count-based per-category conservation and Wilson autonomy policy."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from math import sqrt
from typing import Literal, NamedTuple
from uuid import UUID

from gae.calibration import check_conservation, compute_theta_min
from jm_hosted.models import EvidenceSource, Gate
from jm_hosted.scoring.oracle import Decision


class Issuance(NamedTuple):
    receipt_id: UUID
    category: str
    scored_at: datetime


def category_gate(category: str, decisions: Iterable[Decision | Issuance], finals: Mapping[UUID, str],
                  sources: Mapping[UUID, EvidenceSource] | None = None,
                  *, empty_basis: EvidenceSource = "reported", forced_closed: bool = False) -> Gate:
    window = sorted((d for d in decisions if d.category == category), key=lambda d: (d.scored_at, d.receipt_id))[-100:]
    issued = len(window)
    final_decisions = [d for d in window if d.receipt_id in finals]
    verified = [finals[d.receipt_id] for d in final_decisions]
    v = len(verified)
    reported_count = sum((sources or {}).get(d.receipt_id, "reported") == "reported" for d in final_decisions)
    attested_count = v - reported_count
    basis: Literal["reported", "attested", "mixed"]
    if reported_count and attested_count:
        basis = "mixed"
    elif reported_count:
        basis = "reported"
    elif attested_count:
        basis = "attested"
    else:
        basis = empty_basis
    alpha = v / issued if issued else 0.0
    if not v:
        return Gate(category=category, verified=0, alpha=alpha, q=None, signal=0.0, theta=None,
                    status="CLOSED", evidence_basis=basis, reported_count=0, attested_count=0)
    q = verified.count("CONFIRM") / v
    theta = float(compute_theta_min(alpha, v))
    check = check_conservation(alpha, q, v, theta)
    return Gate(category=category, verified=v, alpha=alpha, q=q, signal=float(check.signal), theta=theta,
                status="OPEN" if v >= 20 and check.passed and not forced_closed else "CLOSED", evidence_basis=basis,
                reported_count=reported_count, attested_count=attested_count)


def wilson_lower(confirmed: int, verified: int) -> float:
    if verified <= 0:
        return 0.0
    z = 1.96
    p = confirmed / verified
    denominator = 1 + z * z / verified
    center = p + z * z / (2 * verified)
    spread = z * sqrt(p * (1 - p) / verified + z * z / (4 * verified * verified))
    return max(0.0, (center - spread) / denominator)


def autonomy(gate: Gate, confirmed: int, admin_act_enabled: bool = False) -> Literal["SHADOW", "PROPOSE", "ACT"]:
    lower = wilson_lower(confirmed, gate.verified)
    if gate.status != "OPEN" or lower < 0.70:
        return "SHADOW"
    if admin_act_enabled and gate.verified >= 80 and lower >= 0.90:
        return "ACT"
    return "PROPOSE"
