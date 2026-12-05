"""tenants router reserved for its later implementation prompt."""
from fastapi import APIRouter
router = APIRouter()

def not_implemented() -> None:
    raise NotImplementedError("tenants router is scheduled for a later prompt")
