"""Second-month and evaluation-panel fixtures for the D01 two-store diagnosis."""

from collections.abc import Sequence
from datetime import date
from zoneinfo import ZoneInfo

from .contracts import Appointment, Rooftop
from .generate import Cohort, local, make_cohort, stream


def diagnosis_followup(
    seed: int, store: Rooftop, november: Sequence[Appointment], *, panel: bool = False
) -> Cohort:
    axis = {
        "pacific/bayshore": "appointment_lead_time",
        "pacific/ridgeline": "confirmation_status",
    }[store.store]
    count = 100 if panel else len(november)
    start = date(2027, 1, 1) if panel else date(2026, 12, 1)
    name = "diagnosis/january-panel" if panel else "diagnosis/december"
    # November fixes the control count at 49. Draw this month's count independently,
    # then use the same D01 risk ordering and paired intervention mechanism.
    rng = stream(seed, name, store.store, "workflow-volume")
    misses = sum(rng.random() < store.no_show for _ in range(count))
    cohort = make_cohort(
        seed,
        name,
        store,
        count,
        start,
        days=31,
        panel=panel,
        discriminator=axis,
        no_shows=misses,
    )
    # Existing bookings enter the new policy at month opening with their booking snapshots.
    opening = local(start, 0, ZoneInfo(store.timezone))
    cohort.appointments = [
        case.model_copy(update={"issued_at": max(opening, case.issued_at)})
        for case in cohort.appointments
    ]
    return cohort
