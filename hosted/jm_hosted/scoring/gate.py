"""Count-based per-category conservation and Wilson autonomy policy."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from math import sqrt
from typing import Literal
from uuid import UUID

from gae.calibration import check_conservation, compute_theta_min
from jm_hosted.models import Gate
from jm_hosted.scoring.oracle import Decision


def category_gate(category: str, decisions: Iterable[Decision], finals: Mapping[UUID, str]) -> Gate:
    window = sorted((d for d in decisions if d.category == category), key=lambda d: (d.scored_at, d.receipt_id))[-100:]
    issued = len(window)
    verified = [finals[d.receipt_id] for d in window if d.receipt_id in finals]
    v = len(verified)
    alpha = v / issued if issued else 0.0
    if not v:
        return Gate(category=category, verified=0, alpha=alpha, q=None, signal=0.0, theta=None, status="CLOSED")
    q = verified.count("CONFIRM") / v
    theta = float(compute_theta_min(alpha, v))
    check = check_conservation(alpha, q, v, theta)
    return Gate(category=category, verified=v, alpha=alpha, q=q, signal=float(check.signal), theta=theta,
                status="OPEN" if v >= 20 and check.passed else "CLOSED")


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
