"""Runtime-neutral typing aliases shared by the hosted API modules."""

from typing import Any, TYPE_CHECKING

from fastapi import Request as FastAPIRequest

if TYPE_CHECKING:
    Request = FastAPIRequest[Any]
else:
    Request = FastAPIRequest

__all__ = ["Request"]
