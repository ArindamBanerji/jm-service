"""Trusted, receipt-scoped outcome adjudication for the in-memory pilot."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from jm_hosted.timing import precedes_receipt
from jm_hosted.models import Verdict

EvidenceState = Literal["pending", "review", "immature", "ambiguous", "success"]


@dataclass(frozen=True)
class TrustedEvidence:
    tenant: str
    receipt_id: UUID
    reference_id: str
    evidence_id: str
    observed_at: datetime
    state: EvidenceState
    successful_action: str | None = None
    legacy_observed_at: str | None = None


@dataclass(frozen=True)
class Decision:
    tenant: str
    space_id: UUID
    receipt_id: UUID
    reference_id: str
    scored_at: datetime
    category: str
    factors: tuple[float, ...]
    recommended_action: str
    cold_action: str
    confidence: float
    entity_id: UUID | None = None
    entity_memory_id: str | None = None
    snapshot_factors: tuple[float, ...] | None = None
    # Factors supplied before entity snapshot/personalization.  Verification
    # uses these for shared-centroid learning; ``factors`` remains the vector
    # used for the recommendation shown at score time.
    raw_factors: tuple[float, ...] | None = None
    agent_id: UUID | None = None
    epoch: int = 0
    brain_epoch: int = 0
    tenant_zdr: bool = False
    reference_tags: tuple[str, ...] = ()
    expertise_source: str | None = None
    is_gold: bool = False
    label_embedding: bytes | None = None
    task_id: UUID | None = None


def learning_factors(decision: Decision) -> tuple[float, ...]:
    """Return pre-personalization factors for shared-centroid updates."""
    return decision.raw_factors or decision.factors


def learning_category(decision: Decision) -> str:
    """Return the immutable category recorded before entity personalization."""
    return decision.category


def adjudicate(decision: Decision, evidence: TrustedEvidence, executed_action: str, now: datetime) -> tuple[Verdict, str | None]:
    """Use a preloaded trusted snapshot, never the caller's claim of success."""
    if (evidence.tenant != decision.tenant or evidence.receipt_id != decision.receipt_id
            or evidence.reference_id != decision.reference_id):
        raise ValueError("Evidence belongs to another case")
    if precedes_receipt(evidence.observed_at, decision.scored_at):
        raise ValueError("Observation time is outside the decision interval")
    if evidence.state != "success":
        return "NO_LABEL", None
    if evidence.successful_action is None or evidence.successful_action != executed_action:
        raise ValueError("Successful action is not verified")
    return ("CONFIRM" if executed_action == decision.recommended_action else "OVERRIDE"), executed_action
