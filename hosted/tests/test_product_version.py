"""Product version through the standalone and mounted readiness endpoints."""
from contextlib import closing
from pathlib import Path
import tomllib
from typing import cast

from fastapi import FastAPI
from fastapi.testclient import TestClient

from jm_hosted.main import create_app


def test_health_version(db_client: TestClient) -> None:
    response = db_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "3.3.0"}

    app = cast(FastAPI, db_client.app)
    assert app.openapi()["info"]["version"] == "3.3.1"
    with (Path(__file__).parents[1] / "pyproject.toml").open("rb") as manifest:
        assert tomllib.load(manifest)["project"]["version"] == "3.3.0"

    # Valid configuration, but startup has not connected the database yet.
    with closing(TestClient(create_app())) as unstarted:
        unavailable = unstarted.get("/health")
        assert unavailable.status_code == 503
<<<<<<< Updated upstream
        assert unavailable.json() == {"status": "unavailable", "stage": "configuration", "version": "3.3.0"}
=======
        assert unavailable.json() == {"status": "unavailable", "version": "3.3.0", "stage": "configuration"}
>>>>>>> Stashed changes


def test_mounted_health_version(db_client: TestClient) -> None:
    parent = FastAPI()
    parent.mount("/jm", db_client.app)
    with closing(TestClient(parent)) as client:
        for path in ("/jm/v1/health", "/jm/health"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.json() == {"status": "ok", "version": "3.3.0"}
        assert client.get("/jm/v1/spaces").status_code == 401
