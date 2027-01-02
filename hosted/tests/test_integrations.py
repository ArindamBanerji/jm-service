import csv
import io
from uuid import uuid4

from fastapi.testclient import TestClient

from tests.ops_helpers import account
from tests.p3_helpers import space
from tests.test_zdr import _verify

ROOT = "/brain/api/integrations"


def test_receipt_projection_and_export(db_client: TestClient) -> None:
    tenant, owner = account(db_client, "pro")
    sid = space(db_client, owner)
    _, foreign = account(db_client, "pro")
    for reference, tags in [("first", ["framework-ragas", "run-demo"]), ("second", ["framework-ragas", "run-demo"]),
                            ("unattributed", ["run-demo"]), ("different", ["framework-ragas", "run-older"])]:
        result = db_client.post(f"/v1/spaces/{sid}/score", headers={**owner, "Idempotency-Key": str(uuid4())},
                                json={"category":"routine", "factors":{"age":.65},
                                      "reference":{"reference_id":reference, "reference_tags":tags}})
        assert result.status_code == 201, result.text
        if reference == "first":
            receipt = result.json()["receipt_id"]
            assert _verify(db_client, tenant, owner, sid, receipt, reference).is_success
    result = db_client.get(ROOT, headers=owner)
    assert result.status_code == 200, result.text
    assert result.headers["Cache-Control"] == "no-store"
    connection, = result.json()
    assert connection["metrics"] == ["age"] and connection["categories"] == ["routine"]
    assert connection["space_id"] == sid and connection["last_run"]["run_id"] == "older"
    history = db_client.get(ROOT + "/ragas/runs", headers=owner).json()
    run = next(r for r in history if r["run_id"] == "demo")
    assert (run["rows_scored"], run["rows_verified"], run["rows_failed"], run["status"]) == (
        2, 1, None, "Partially verified")
    path = ROOT + f"/ragas/runs/demo/export?space_id={sid}"
    export = db_client.get(path, headers=owner)
    assert export.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(export.text)))
    assert len(rows) == 2 and {r["factor_age"] for r in rows} == {"0.65"}
    assert "Unverified" in {r["verification"] for r in rows}
    assert db_client.get(ROOT, headers=foreign).json() == []
    assert db_client.get(path, headers=foreign).status_code == 404
    assert db_client.get(ROOT).status_code == 401
    _, free = account(db_client, "free")
    assert db_client.get(path, headers=free).status_code == 403
