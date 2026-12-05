from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from jm_hosted.scoring.gate import autonomy, category_gate, wilson_lower
from jm_hosted.scoring.oracle import Decision


def decisions(count: int, category: str = "routine") -> list[Decision]:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [Decision("tenant-a", uuid4(), uuid4(), "case", start + timedelta(seconds=i),
                     category, (.5,), "schedule_am", "schedule_am", .8) for i in range(count)]


def test_empty_categories_closed(client: TestClient, headers: dict, created_space: str) -> None:
    response = client.get(f"/v1/spaces/{created_space}/gate", headers=headers)
    assert response.status_code == 200
    gates = response.json()["categories"]
    assert len(gates) == 5 and all(g["status"] == "CLOSED" and g["q"] is None and g["signal"] == 0 for g in gates)


def test_under_twenty_closed() -> None:
    rows = decisions(19)
    gate = category_gate("routine", rows, {r.receipt_id: "CONFIRM" for r in rows})
    assert gate.verified == 19 and gate.status == "CLOSED"


def test_twenty_open() -> None:
    rows = decisions(20)
    gate = category_gate("routine", rows, {r.receipt_id: "CONFIRM" for r in rows})
    assert gate.verified == 20 and gate.alpha == 1 and gate.q == 1 and gate.status == "OPEN"


def test_low_alpha_closed() -> None:
    rows = decisions(100)
    gate = category_gate("routine", rows, {r.receipt_id: "CONFIRM" for r in rows[:20]})
    assert gate.verified == 20 and gate.alpha == .2 and gate.status == "CLOSED"


def test_category_independence() -> None:
    first = decisions(20)
    second = decisions(3, "warranty")
    final = {r.receipt_id: "CONFIRM" for r in first + second}
    assert category_gate("routine", first + second, final).status == "OPEN"
    assert category_gate("warranty", first + second, final).status == "CLOSED"


def test_shadow_when_closed() -> None:
    rows = decisions(19)
    gate = category_gate("routine", rows, {r.receipt_id: "CONFIRM" for r in rows})
    assert autonomy(gate, 19) == "SHADOW"


def test_propose_and_wilson() -> None:
    rows = decisions(20)
    gate = category_gate("routine", rows, {r.receipt_id: "CONFIRM" for r in rows})
    assert .8 < wilson_lower(20, 20) < 1
    assert autonomy(gate, 20) == "PROPOSE"


def test_window_evicts_oldest_score() -> None:
    rows = decisions(101)
    gate = category_gate("routine", rows, {rows[0].receipt_id: "CONFIRM"})
    assert gate.verified == 0 and gate.alpha == 0 and gate.q is None


def test_act_requires_operator_flag_and_eighty_labels() -> None:
    rows = decisions(80)
    gate = category_gate("routine", rows, {r.receipt_id: "CONFIRM" for r in rows})
    assert autonomy(gate, 80) == "PROPOSE"
    assert autonomy(gate, 80, admin_act_enabled=True) == "ACT"
