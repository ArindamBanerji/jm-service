"""Wire contracts for the v3.2 feedback loop."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from jm_hosted.models import Name, Unit, Wire

FeedbackType = Literal["explicit_correction", "implicit_accept", "implicit_override"]
SignalType = Literal["accepted", "overridden"]


class FeedbackEvent(Wire):
    """A durable preference signal tied to one immutable scoring receipt."""

    event_id: UUID | None = None
    receipt_id: UUID
    feedback_type: FeedbackType
    preferred_action: Name
    rejected_action: Name | None = None
    weight: Unit = Field(default=1.0)
    context: dict[str, Any] | None = None
    created_at: datetime | None = None


class FeedbackConfig(Wire):
    implicit_weight: Unit = 0.3
    explicit_weight: Unit = 1.0
    min_feedback_before_update: int = Field(default=5, ge=1, le=1000)
    enabled: bool = False


class FeedbackStats(Wire):
    expert: dict[str, Any] | None = None
    total_events: int = Field(default=0, ge=0)
    explicit_count: int = Field(default=0, ge=0)
    implicit_count: int = Field(default=0, ge=0)
    implicit_accepted: int = Field(default=0, ge=0)
    preference_updates_applied: int = Field(default=0, ge=0)
    last_feedback_at: datetime | None = None
