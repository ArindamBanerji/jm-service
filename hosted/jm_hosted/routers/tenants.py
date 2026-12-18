"""Operator-authenticated tenant provisioning."""
from fastapi import APIRouter
from jm_hosted.routers.admin import create_tenant

router = APIRouter()
router.add_api_route("/tenants", create_tenant, methods=["POST"], status_code=201)
