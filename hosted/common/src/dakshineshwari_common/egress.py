"""Deployment-wide outbound integration policy for JM and DLJ."""
import os


def no_egress() -> bool:
    value = os.environ.get("ENTERPRISE_NO_EGRESS", "false").strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError("Invalid ENTERPRISE_NO_EGRESS")
