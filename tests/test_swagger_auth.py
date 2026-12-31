"""Verify the customer docs and tenant auth in each supported app layout."""
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

import combined_app
from jm_hosted.main import create_app


@pytest.mark.parametrize("combined", [False, True])
def test_swagger_auth(combined, monkeypatch):
    hosted = create_app(in_memory=True)
    app = combined_app.app if combined else hosted
    monkeypatch.setattr(app, "state", hosted.state)
    prefix = "/jm" if combined else ""
    with closing(TestClient(app)) as client:
        docs = client.get("/jm/docs")
        assert docs.status_code == 200
        assert '"persistAuthorization": true' in docs.text
        assert '"tryItOutEnabled": true' in docs.text
        schema = client.get("/jm/openapi.json").json()
        assert schema["components"]["securitySchemes"]["TenantBearer"]["scheme"] == "bearer"
        spaces = prefix + "/v1/spaces"
        operation = schema["paths"][spaces]["get"]
        assert operation["security"] == [{"TenantBearer": []}]
        assert not any(p["name"].lower() == "x-api-key" for p in operation.get("parameters", []))
        assert not schema["paths"][prefix + "/register"]["post"].get("security")
        assert client.get(spaces).status_code == 401
        assert client.get(spaces, headers={"Authorization": "Bearer demo-owner-a"}).status_code == 200
