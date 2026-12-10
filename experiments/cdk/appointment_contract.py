"""Normalized synthetic appointment fields used by the CDK pilot."""

from typing import Literal, get_args

Service = Literal[
    "express_maintenance",
    "brake_service",
    "diagnostic",
    "recall_campaign",
    "warranty_repair",
    "transmission_service",
    "body_estimate",
]
SERVICES: tuple[str, ...] = get_args(Service)
FACTORS = (
    "promised_time_slot",
    "days_since_last_visit",
    "repair_order_type",
    "customer_visit_count",
    "advisor_utilization",
    "prior_show_rate",
)

# C27 hosted spaces have immutable axes. These are positional aliases for synthetic inputs.
LEGACY_FACTORS = dict(
    zip(
        FACTORS,
        (
            "time_of_day",
            "vehicle_age",
            "service_type",
            "customer_tenure",
            "advisor_load",
            "prior_attendance",
        ),
    )
)
ARCHIVE_FIELDS = {old: new for new, old in LEGACY_FACTORS.items()}
ARCHIVE_FIELDS["requested_time"] = "promised_time_slot"


def repair_type_value(service: str) -> float:
    return round(SERVICES.index(service) / (len(SERVICES) - 1), 4)
