"""Space-scoped task requests and receipts."""
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, JsonValue, StringConstraints, computed_field, field_validator

from jm_hosted.models import Wire

TaskStatus = Literal["open", "completed", "partial", "failed"]
TaskName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class TaskCreate(Wire):
    name: TaskName
    task_id: UUID | None = None
    agent_id: UUID | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    expected_steps: int | None = Field(default=None, ge=1)


class TaskPatch(Wire):
    status: TaskStatus | None = None
    metadata: dict[str, JsonValue] | None = None


class Task(Wire):
    id: UUID
    space_id: UUID
    agent_id: UUID | None
    name: TaskName
    status: TaskStatus
    metadata: dict[str, JsonValue]
    created_at: datetime
    completed_at: datetime | None
    expected_steps: int | None
    decision_count: int
    verified_count: int
    verified_correct: int

    @field_validator("created_at", "completed_at")
    @classmethod
    def utc(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    @computed_field
    def accuracy(self) -> float | None:
        return self.verified_correct / self.verified_count if self.verified_count else None


class TaskDecision(Wire):
    receipt_id: UUID
    category: str
    action: str
    verified: bool
    correct: bool | None


class TaskDetail(Task):
    decisions: list[TaskDecision]


class TaskPage(Wire):
    items: list[Task]
    next_cursor: UUID | None
