from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from jm_hosted.scoring.gate import category_gate
from jm_hosted.scoring.oracle import Decision, learning_category


def test_gate_uses_receipt_category_when_entity_vector_is_adjusted() -> None:
    space_id = uuid4()
    decision = Decision(
        "tenant-a",
        space_id,
        uuid4(),
        "boundary-entity",
        datetime.now(timezone.utc),
        "raw",
        (0.98,),
        "approve",
        "approve",
        0.8,
        raw_factors=(0.12,),
    )
    rows = [
        Decision(
            "tenant-a",
            space_id,
            uuid4(),
            f"case-{index}",
            datetime.now(timezone.utc),
            "raw",
            (0.12,),
            "approve",
            "approve",
            0.8,
        )
        for index in range(20)
    ]
    finals = {row.receipt_id: "CONFIRM" for row in rows}

    raw_gate = category_gate(learning_category(decision), rows, finals)
    adjusted_gate = category_gate("adjusted", rows, finals)

    assert raw_gate.status == "OPEN"
    assert adjusted_gate.status == "CLOSED"

