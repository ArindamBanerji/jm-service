"""Reusable validation for hosted request fields."""
from typing import Annotated
from uuid import UUID

from fastapi import Header
from pydantic import AfterValidator, AwareDatetime, BeforeValidator, Field
from pydantic_core import PydanticCustomError

from jm_hosted.common.pii_validator import has_sensitive_text, valid_machine_id
from jm_hosted.timing import normalize_timestamp


def screen_text(value: str) -> str:
    if has_sensitive_text(value):
        raise PydanticCustomError("sensitive_data", "Sensitive data is not allowed")
    return value


def machine_id(value: str) -> str:
    if not valid_machine_id(value):
        screen_text(value)
        raise PydanticCustomError("machine_id", "Invalid machine identifier")
    return value


Name = Annotated[str, Field(min_length=1, max_length=128)]
Opaque = Annotated[str, Field(strict=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
ReferenceId = Annotated[Opaque, AfterValidator(screen_text)]
SpaceName = Annotated[Name, AfterValidator(screen_text)]
MachineId = Annotated[Name, AfterValidator(machine_id)]
UtcTimestamp = Annotated[AwareDatetime, AfterValidator(normalize_timestamp)]


def idempotency_uuid(value: object) -> UUID:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise PydanticCustomError("uuid_parsing", "must be UUID")


IdempotencyKey = Annotated[UUID, BeforeValidator(idempotency_uuid), Header(alias="Idempotency-Key")]
