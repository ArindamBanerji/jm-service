"""Chronological local GAE arm. Only adjudicated synthetic feedback can train it."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Literal

import numpy as np
from gae.profile_scorer import ProfileScorer

from .contracts import (
    ACTIONS,
    CATEGORIES,
    FACTORS,
    Appointment,
    Category,
    DecisionCase,
    Evidence,
    Gate,
    Observation,
    Policy,
    Rank,
    Receipt,
    Scope,
    ServiceFlag,
    canonical,
    digest,
)


class Arm:
    def __init__(
        self,
        scope: Scope,
        prior: Sequence[float] | None = None,
        *,
        policy: Policy = Policy(),
        frozen: bool = False,
    ):
        self.scope = scope
        self.policy = policy
        self.frozen = frozen
        self.actions = ACTIONS[scope.kind]
        shape = (len(CATEGORIES), len(self.actions), len(FACTORS[scope.kind]))
        flat = np.full(np.prod(shape), 0.5) if prior is None else np.asarray(prior, dtype=float)
        if flat.shape != (np.prod(shape),) or not np.isfinite(flat).all() or np.any((flat < 0) | (flat > 1)):
            raise ValueError("Prior must be a finite, normalized C-order vector of the exact axis size")
        self.prior_hash = digest(canonical(flat.tolist()))
        self._scorer = ProfileScorer(
            flat.copy().reshape(shape),
            list(self.actions),
            categories=list(CATEGORIES),
            factors=list(FACTORS[scope.kind]),
            eta_override=0.01,
            auto_pause_on_amber=False,
        )
        self.sequence = self.revision = 0
        self._clock: datetime | None = None
        self._issued: dict[str, tuple[DecisionCase, Receipt]] = {}
        self._observed: dict[tuple[str, str], tuple[Evidence, Observation]] = {}
        self._execution: dict[str, str] = {}
        self._final: dict[str, Observation] = {}
        self._recent: dict[Category, deque[str]] = {c: deque(maxlen=policy.window) for c in CATEGORIES}
        self._verified = dict.fromkeys(CATEGORIES, 0)
        self._at_closure = dict.fromkeys(CATEGORIES, 0)
        self._state: dict[Category, Literal["OPEN", "CLOSED"]] = dict.fromkeys(CATEGORIES, "CLOSED")
        self._batch = dict.fromkeys(CATEGORIES, 0)
        self._transition = dict.fromkeys(CATEGORIES, 0)
        self._reason = dict.fromkeys(CATEGORIES, "cold_start")

    def centroids(self) -> tuple[float, ...]:
        return tuple(float(x) for x in self._scorer.mu.ravel(order="C"))

    def _validate_case(self, case: DecisionCase) -> None:
        if case.store != self.scope.store or isinstance(case, Appointment) != (
            self.scope.kind == "attendance"
        ):
            raise ValueError("Case is outside this arm")
        if case.assignment == "holdout" or isinstance(case, ServiceFlag) and case.safety:
            raise ValueError("Holdout or safety bypass is ineligible for scoring")

    def _rank(self, case: DecisionCase) -> tuple[Rank, ...]:
        self._validate_case(case)
        scores = self._scorer.score(np.asarray(case.factors), CATEGORIES.index(case.category))
        order = sorted(range(len(self.actions)), key=lambda i: (-scores.probabilities[i], i))
        return tuple(Rank(action=self.actions[i], confidence=float(scores.probabilities[i])) for i in order)

    def evaluate_panel(self, cases: Iterable[DecisionCase]) -> tuple[tuple[Rank, ...], ...]:
        """Score without issuance, clock, support, centroids or evidence mutation."""
        return tuple(self._rank(case) for case in cases)

    def _advance(self, at: datetime) -> None:
        if at.tzinfo is None or self._clock is not None and at < self._clock:
            raise ValueError("Replay events must use a nondecreasing aware clock")
        self._clock = at
        self.sequence += 1

    def issue(self, case: DecisionCase) -> Receipt:
        if case.assignment == "panel":
            raise ValueError("Use evaluate_panel for held-out evaluation")
        prior_issue = self._issued.get(case.id)
        if prior_issue:
            if prior_issue[0] != case:
                raise ValueError("Case ID reused with different inputs")
            return prior_issue[1]
        ranked = self._rank(case)
        self._advance(case.issued_at)
        gate = self.snapshot(case.category)
        key = digest(
            canonical(
                [
                    self.scope.model_dump(),
                    self.prior_hash,
                    self.policy.model_dump(),
                    self.frozen,
                    case.model_dump(mode="json"),
                    self.revision,
                    gate.model_dump(),
                    [r.model_dump() for r in ranked],
                ]
            )
        )
        receipt_id = "replay-" + key
        receipt = Receipt(
            id=receipt_id,
            scope=self.scope,
            mode="replay",
            case_id=case.id,
            appointment=case.id if isinstance(case, Appointment) else case.appointment,
            line=None if isinstance(case, Appointment) else case.line,
            issued_at=case.issued_at,
            category=case.category,
            factors=case.factors,
            ranked=ranked,
            recommended=ranked[0].action,
            executed_action=None,
            gate_at_issue=gate,
            tier="SUGGEST" if gate.state == "OPEN" else "SHADOW",
            policy=case.policy,
            revision=self.revision,
        )
        self._recent[case.category].append(receipt_id)
        self._issued[case.id] = (case, receipt)
        return receipt

    def observe(
        self,
        receipt: Receipt,
        executed_action: str,
        matured_evidence: Evidence,
        *,
        as_of: datetime | None = None,
    ) -> Observation:
        evidence = matured_evidence
        saved = self._issued.get(receipt.case_id)
        if not saved or receipt != saved[1] or evidence.receipt_id != receipt.id:
            raise ValueError("Evidence requires the original issued receipt")
        case = saved[0]
        ro = evidence.outcome
        if (ro.appointment, ro.store, ro.line) != (receipt.appointment, receipt.scope.store, receipt.line):
            raise ValueError("Outcome scope differs from the receipt")
        if ro.flag != (case.id if isinstance(case, ServiceFlag) else None):
            raise ValueError("Flag differs from the receipt")
        if executed_action not in self.actions or evidence.supported_action not in (None, executed_action):
            raise ValueError("Evidence must support the action actually executed")
        if self._execution.get(receipt.id, executed_action) != executed_action:
            raise ValueError("Executed action changed after observation")
        if evidence.oracle_action is not None and evidence.oracle_action not in self.actions:
            raise ValueError("Unknown evaluation action")
        key = (receipt.id, ro.event_id)
        previous = self._observed.get(key)
        if previous:
            if previous[0] != evidence or previous[1].executed_action != executed_action:
                raise ValueError("Conflicting event replay")
            return previous[1]
        if receipt.id in self._final:
            raise ValueError("Receipt already finalized")
        at = as_of if as_of is not None else ro.observed_at
        if not receipt.issued_at <= ro.observed_at <= at:
            raise ValueError("Observation outside issue/replay clock bounds")
        if (
            isinstance(case, Appointment)
            and ro.outcome in ("show", "no_show")
            and ro.observed_at < case.scheduled_at
        ):
            raise ValueError("Attendance has not matured")
        if (
            isinstance(case, Appointment)
            and ro.outcome == "no_show"
            and ro.disposition == "mature"
            and ro.observed_at < case.no_show_cutoff
        ):
            raise ValueError("No-show cannot mature before the store-local cutoff")
        eligible = ro.disposition == "mature" and ro.outcome in (
            ("show", "no_show") if isinstance(case, Appointment) else ("approved", "declined")
        )
        self._advance(at)
        verdict: Literal["CONFIRM", "OVERRIDE", "NO_LABEL"] = "NO_LABEL"
        learned = False
        if eligible and evidence.supported_action is not None:
            correct = receipt.recommended == executed_action
            verdict = "CONFIRM" if correct else "OVERRIDE"
            # Local reviewed learning and automation are independent. Frozen arms only observe.
            if not self.frozen and receipt.id in self._recent[case.category]:
                self._scorer.update(
                    np.asarray(receipt.factors),
                    CATEGORIES.index(case.category),
                    self.actions.index(receipt.recommended),
                    correct=correct,
                    gt_action_index=self.actions.index(executed_action),
                    confidence=receipt.ranked[0].confidence,
                )
                self.revision += 1
                learned = True
            self._verified[receipt.category] += 1
        result = Observation(
            receipt_id=receipt.id,
            event_id=ro.event_id,
            executed_action=executed_action,
            oracle_action=evidence.oracle_action,
            verdict=verdict,
            learned=learned,
            revision=self.revision,
        )
        if verdict != "NO_LABEL":
            self._final[receipt.id] = result
        self._execution[receipt.id] = executed_action
        self._observed[key] = (evidence, result)
        return result

    def snapshot(self, category: Category) -> Gate:
        window = self._recent[category]
        finals = [self._final[r] for r in window if r in self._final]
        correct = sum(item.verdict == "CONFIRM" for item in finals)
        return Gate(
            scope=self.scope,
            category=category,
            sequence=self.sequence,
            state=self._state[category],
            verified=self._verified[category],
            issued_recent=len(window),
            final_recent=len(finals),
            correct_recent=correct,
            accuracy=correct / len(finals) if finals else None,
            threshold=self.policy.threshold,
            batch=self._batch[category],
            last_transition=self._transition[category],
            reason=self._reason[category],
        )

    def evaluate_gate(self, category: Category, at: datetime) -> Gate:
        """D02 supplies the scheduled batch times. Observations alone never flip a gate."""
        self._advance(at)
        before = self.snapshot(category)
        enough = before.final_recent >= self.policy.minimum
        recovered = (
            not self._at_closure[category]
            or before.state == "OPEN"
            or before.verified - self._at_closure[category] >= self.policy.reopen_minimum
        )
        opened = enough and recovered and before.accuracy is not None and before.accuracy >= before.threshold
        self._state[category] = "OPEN" if opened else "CLOSED"
        self._batch[category] += 1
        self._reason[category] = (
            "qualified"
            if opened
            else "insufficient_support"
            if not enough
            else "recovery_support"
            if not recovered
            else "below_threshold"
        )
        if self._state[category] != before.state:
            self._transition[category] = self.sequence
            if not opened:
                self._at_closure[category] = before.verified
        return self.snapshot(category)
