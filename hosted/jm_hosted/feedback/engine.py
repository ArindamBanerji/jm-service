"""Conservation-gated preference feedback processing.

The engine deliberately keeps preference events outside the binary verification
gate counters.  It accepts a receipt context from either the in-memory fixture
or the database route and applies updates only after the caller confirms that
the same category gate is open.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any
from uuid import UUID, uuid4

import numpy as np

from .contracts import FeedbackConfig, FeedbackEvent, FeedbackStats, FeedbackType, SignalType


@dataclass(frozen=True)
class ReceiptContext:
    receipt_id: UUID
    tenant_id: str
    space_id: UUID
    category: str
    category_index: int
    scored_action: str
    factors: tuple[float, ...]
    actions: tuple[str, ...]
    ranked_actions: tuple[str, ...] = ()
    reviewer_id: str | None = None
    reason: str | None = None
    queue_review: bool = False

    @property
    def alternate_action(self) -> str | None:
        for action in self.ranked_actions:
            if action != self.scored_action:
                return action
        for action in self.actions:
            if action != self.scored_action:
                return action
        return None


@dataclass
class _StoredEvent:
    event: FeedbackEvent
    tenant_id: str
    space_id: UUID
    context: ReceiptContext
    applied: bool = False


class FeedbackDisabledError(PermissionError):
    """Raised when a tenant has not explicitly enabled feedback learning."""


class DuplicateCorrectionError(ValueError):
    """This action was already recorded as an expert correction for the receipt."""


class FeedbackEngine:
    """Store and apply explicit/implicit feedback for scoped spaces."""

    def __init__(self) -> None:
        self._configs: dict[tuple[str, UUID], FeedbackConfig] = {}
        self._events: dict[tuple[str, UUID], list[_StoredEvent]] = {}
        self._scorer_resets: dict[tuple[str, UUID], datetime] = {}
        self._scorers: dict[tuple[str, UUID], Any] = {}
        self._last_gate: dict[tuple[str, UUID], str] = {}

    def config(self, tenant_id: str, space_id: UUID) -> FeedbackConfig:
        return self._configs.get((tenant_id, space_id), FeedbackConfig())

    def set_config(self, tenant_id: str, space_id: UUID, config: FeedbackConfig) -> FeedbackConfig:
        self._configs[(tenant_id, space_id)] = config
        return config

    def reset_scorer(self, tenant_id: str, space_id: UUID, scorer: Any, stamp: datetime) -> None:
        self.register_scorer(tenant_id, space_id, scorer)
        self._scorer_resets[tenant_id, space_id] = stamp

    def register_scorer(self, tenant_id: str, space_id: UUID, scorer: Any) -> None:
        self._scorers[(tenant_id, space_id)] = scorer

    def process_explicit_correction(self, receipt_id: UUID, correct_action: str, *,
                                    receipt: ReceiptContext | None = None,
                                    tenant_id: str = "default", space_id: UUID | None = None,
                                    gate_status: str = "CLOSED",
                                    prior_actions: Sequence[str] | None = None) -> dict[str, Any]:
        context = self._context(receipt_id, receipt, tenant_id, space_id)
        config = self.config(context.tenant_id, context.space_id)
        if not context.queue_review or (context.tenant_id, context.space_id) in self._configs:
            self._require_enabled(config)
        if correct_action not in context.actions:
            raise ValueError("Unknown action")
        if prior_actions is None:
            prior_actions = [item.event.preferred_action for item in self._events.get(
                (context.tenant_id, context.space_id), []) if item.event.receipt_id == receipt_id
                and item.event.feedback_type == "explicit_correction"]
        if (context.queue_review and prior_actions) or correct_action in prior_actions:
            raise DuplicateCorrectionError("Correction already recorded for this receipt")
        rejected = prior_actions[-1] if prior_actions else context.scored_action
        if correct_action == rejected:
            raise ValueError("Correct action must differ from the scored action")
        return self._record(context, "explicit_correction", correct_action,
                            rejected, config.explicit_weight, gate_status)

    def process_implicit_signal(self, receipt_id: UUID, signal_type: SignalType, *,
                                chosen_action: str | None = None,
                                receipt: ReceiptContext | None = None,
                                tenant_id: str = "default", space_id: UUID | None = None,
                                gate_status: str = "CLOSED") -> dict[str, Any]:
        context = self._context(receipt_id, receipt, tenant_id, space_id)
        config = self.config(context.tenant_id, context.space_id)
        self._require_enabled(config)
        if signal_type not in ("accepted", "overridden"):
            raise ValueError("signal_type must be accepted or overridden")
        if signal_type == "accepted":
            preferred, rejected = context.scored_action, context.alternate_action
            if rejected is None:
                raise ValueError("Receipt has no alternate action for implicit feedback")
            feedback_type: FeedbackType = "implicit_accept"
        else:
            if chosen_action is None or chosen_action not in context.actions:
                raise ValueError("chosen_action is required for an overridden signal")
            if chosen_action == context.scored_action:
                raise ValueError("chosen_action must differ from the scored action")
            preferred, rejected = chosen_action, context.scored_action
            feedback_type = "implicit_override"
        return self._record(context, feedback_type, preferred, rejected,
                            config.implicit_weight, gate_status)

    def batch_apply_queued(self, *, tenant_id: str, space_id: UUID,
                           gate_status: str = "CLOSED", category: str | None = None) -> int:
        key = (tenant_id, space_id)
        self._last_gate[key] = gate_status
        config = self.config(tenant_id, space_id)
        if key not in self._configs and any(r.context.queue_review for r in self._events.get(key, ())):
            config = FeedbackConfig(enabled=True, min_feedback_before_update=1)
        if not config.enabled or gate_status != "OPEN":
            return 0
        events = [item for item in self._events.get(key, [])
                  if (category is None or item.context.category == category)
                  and (key not in self._scorer_resets or item.event.created_at is not None
                       and item.event.created_at > self._scorer_resets[key])]
        if len(events) < config.min_feedback_before_update:
            return 0
        applied = 0
        for stored in sorted(events, key=lambda item: item.event.created_at or datetime.min.replace(tzinfo=timezone.utc)):
            if stored.applied:
                continue
            if self._apply(stored, self._scorers.get(key)):
                stored.applied = True
                applied += 1
        return applied

    def stats(self, tenant_id: str, space_id: UUID) -> FeedbackStats:
        events = self._events.get((tenant_id, space_id), [])
        explicit = sum(item.event.feedback_type == "explicit_correction" for item in events)
        implicit = len(events) - explicit
        applied = sum(item.applied for item in events)
        last = max((item.event.created_at for item in events if item.event.created_at is not None), default=None)
        return FeedbackStats(total_events=len(events), explicit_count=explicit,
                             implicit_count=implicit, preference_updates_applied=applied,
                             implicit_accepted=sum(item.event.feedback_type == "implicit_accept" for item in events),
                             last_feedback_at=last)

    def event(self, tenant_id: str, space_id: UUID, event_id: UUID) -> FeedbackEvent | None:
        for stored in self._events.get((tenant_id, space_id), []):
            if stored.event.event_id == event_id:
                return stored.event
        return None

    def corrected_receipts(self, tenant: str, sid: UUID) -> set[UUID]:
        return {r.event.receipt_id for r in self._events.get((tenant, sid), [])
                if r.event.feedback_type == "explicit_correction"}

    def personal(self, tenant: str, sid: UUID, who: str) -> list[_StoredEvent]:
        return [r for r in self._events.get((tenant, sid), []) if r.context.reviewer_id == who
                and r.event.feedback_type == "explicit_correction"]

    def pending_events(self, tenant_id: str, space_id: UUID) -> list[FeedbackEvent]:
        return [stored.event for stored in self._events.get((tenant_id, space_id), []) if not stored.applied]

    def history(self, tenant_id: str, space_id: UUID, limit: int, offset: int = 0) -> list[dict[str, Any]]:
        rows = self._events.get((tenant_id, space_id), [])
        end = max(0, len(rows) - offset)
        fields = {"event_id", "receipt_id", "feedback_type", "preferred_action", "rejected_action", "created_at"}
        return [{**item.event.model_dump(include=fields), **self.impact(item.event.context), "applied": item.applied}
                for item in reversed(rows[max(0, end - limit):end])]

    def apply_persisted_event(self, event: FeedbackEvent, context: ReceiptContext, scorer: Any,
                              *, config: FeedbackConfig | None = None) -> bool:
        """Apply one durable event through the same bounded preference update."""
        stored = _StoredEvent(event=event, tenant_id=context.tenant_id,
                              space_id=context.space_id, context=context)
        return self._apply(stored, scorer)

    def _record(self, context: ReceiptContext, feedback_type: FeedbackType, preferred: str,
                rejected: str | None, weight: float, gate_status: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc)  # TIMING-SAFE: server-owned UTC timestamp
        event = FeedbackEvent(event_id=uuid4(), receipt_id=context.receipt_id,
                              feedback_type=feedback_type, preferred_action=preferred,
                              rejected_action=rejected, weight=weight, created_at=now,
                              context={"category": context.category, "category_index": context.category_index,
                                       "gate_status": gate_status, "factors": list(context.factors),
                                       "actions": list(context.actions),
                                       **({"reason": context.reason} if context.reason else {})})
        stored = _StoredEvent(event=event, tenant_id=context.tenant_id,
                              space_id=context.space_id, context=context)
        key = (context.tenant_id, context.space_id)
        self._events.setdefault(key, []).append(stored)
        self._last_gate[key] = gate_status
        config = self.config(*key)
        if gate_status == "OPEN" and (context.queue_review or len(self._events[key]) >= config.min_feedback_before_update):
            self.batch_apply_queued(tenant_id=context.tenant_id, space_id=context.space_id,
                                    gate_status=gate_status, category=context.category)
        return {"event_id": event.event_id, "applied": stored.applied,
                "gate_status": gate_status, "feedback_type": feedback_type}

    @staticmethod
    def impact(context: dict[str, Any] | None) -> dict[str, float]:
        return {key: context[key] for key in ("score_before", "score_after") if context and key in context}

    def _apply(self, stored: _StoredEvent, scorer: Any) -> bool:
        if stored.event.rejected_action is None:
            return False
        if scorer is None:
            return False
        factors = np.asarray(stored.context.factors, dtype=np.float64)
        winner = stored.context.actions.index(stored.event.preferred_action)
        measure = stored.event.feedback_type == "explicit_correction" and callable(getattr(scorer, "score", None))
        before = float(scorer.score(factors, category_index=stored.context.category_index).probabilities[winner]) if measure else None
        weight = float(stored.event.weight)
        method = getattr(scorer, "update_preference", None)
        if callable(method):
            result = method(factors,
                            category_index=stored.context.category_index,
                            winner_action_index=winner,
                            loser_action_index=stored.context.actions.index(stored.event.rejected_action),
                            margin=1.0 if stored.event.feedback_type == "explicit_correction" else 0.0,
                            eta_pref=0.005 * weight)
            applied = not isinstance(result, Mapping) or not result.get("skipped", False)
        else:
            applied = self._fallback_profile_update(scorer, stored, weight)
        if applied and before is not None and stored.event.context is not None:
            after = scorer.score(factors, category_index=stored.context.category_index).probabilities[winner]
            stored.event.context.update(score_before=before, score_after=float(after))
        return applied

    @staticmethod
    def _fallback_profile_update(scorer: Any, stored: _StoredEvent, weight: float) -> bool:
        """Apply the same bounded geometry to legacy ProfileScorer ``mu``."""
        mu = getattr(scorer, "mu", None)
        if mu is None or not hasattr(mu, "shape"):
            return False
        winner_index = stored.context.actions.index(stored.event.preferred_action)
        loser_index = stored.context.actions.index(stored.event.rejected_action or "")
        factors = np.asarray(stored.context.factors, dtype=np.float64)
        winner = np.asarray(mu[stored.context.category_index, winner_index], dtype=np.float64)
        loser = np.asarray(mu[stored.context.category_index, loser_index], dtype=np.float64)
        delta = float(np.sum((loser - factors) ** 2) - np.sum((winner - factors) ** 2))
        sigma = 1.0 / (1.0 + math.exp(-max(-500.0, min(500.0, delta / 0.1))))
        target = 1.0 if stored.event.feedback_type == "explicit_correction" else 0.5
        scale = max(0.0, target - sigma) * 0.005 * weight * 20.0
        if scale == 0.0:
            return False
        mu[stored.context.category_index, winner_index] = np.clip(winner + scale * (factors - winner), 0.0, 1.0)
        mu[stored.context.category_index, loser_index] = np.clip(loser - scale * (factors - loser), 0.0, 1.0)
        return True

    def _context(self, receipt_id: UUID, receipt: ReceiptContext | None,
                 tenant_id: str, space_id: UUID | None) -> ReceiptContext:
        if receipt is not None:
            if receipt.tenant_id != tenant_id or (space_id is not None and receipt.space_id != space_id):
                raise LookupError("Receipt not found")
            return receipt
        if space_id is None:
            raise LookupError("Receipt not found")
        for stored in self._events.get((tenant_id, space_id), []):
            if stored.context.receipt_id == receipt_id:
                return stored.context
        raise LookupError("Receipt not found")

    @staticmethod
    def _require_enabled(config: FeedbackConfig) -> None:
        if not config.enabled:
            raise FeedbackDisabledError("Feedback is disabled")
