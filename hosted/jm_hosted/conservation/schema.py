"""Revision 029 storage. Keep older migration table definitions frozen."""

from typing import Any

import sqlalchemy as sa
from jm_hosted.db.models import (
    tenants,
    spaces,
    api_keys,
    uuid_type,
    timestamp,
    json_type,
)

metadata = sa.MetaData()


def tenant_key() -> sa.Column[Any]:
    return sa.Column(
        "tenant_id",
        uuid_type,
        sa.ForeignKey(tenants.c.id, ondelete="CASCADE"),
        primary_key=True,
    )


def counter(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.BigInteger, nullable=False, server_default="0")


def scoped() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", "space_id"], [spaces.c.tenant_id, spaces.c.id], ondelete="CASCADE"
    )


policy = sa.Table(
    "tenant_conservation",
    metadata,
    tenant_key(),
    sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("theta_min_aggregate", sa.Float, nullable=False, server_default="0"),
    counter("rate_ppm"),
    sa.Column("closure", sa.String(20), nullable=False, server_default="LIFO"),
    counter("revision"),
    counter("seq"),
    counter("issued_window"),
    counter("verified"),
    counter("confirmed"),
    sa.Column("evaluated_minute", sa.BigInteger),
    sa.Column("first_complete_day", sa.Date),
    sa.Column("updated_at", timestamp),
    sa.Column("updater", uuid_type),
    sa.CheckConstraint("rate_ppm BETWEEN 0 AND 1000000 AND theta_min_aggregate >= 0"),
    sa.CheckConstraint(
        "confirmed >= 0 AND confirmed <= verified AND verified <= issued_window"
    ),
)
grants = sa.Table(
    "tenant_conservation_permissions",
    metadata,
    tenant_key(),
    sa.Column(
        "key_id",
        uuid_type,
        sa.ForeignKey(api_keys.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    sa.Column("can_admin", sa.Boolean, nullable=False),
)
changes = sa.Table(
    "tenant_conservation_changes",
    metadata,
    tenant_key(),
    sa.Column("request_key", uuid_type, primary_key=True),
    sa.Column("actor", uuid_type, nullable=False),
    sa.Column("revision", sa.BigInteger, nullable=False),
    sa.Column("request_hash", sa.String(64), nullable=False),
    sa.Column("result", json_type, nullable=False),
)


def totals() -> list[Any]:
    return [
        counter("issued"),
        counter("act_authorized"),
        sa.CheckConstraint("issued >= act_authorized AND act_authorized >= 0"),
    ]


days = sa.Table(
    "tenant_gate_windows",
    metadata,
    tenant_key(),
    sa.Column("utc_day", sa.Date, primary_key=True),
    *totals(),
    counter("policy_revision"),
)
space_days = sa.Table(
    "tenant_gate_space_days",
    metadata,
    tenant_key(),
    sa.Column("utc_day", sa.Date, primary_key=True),
    sa.Column("space_id", uuid_type, primary_key=True),
    *totals(),
    scoped(),
)
windows = sa.Table(
    "tenant_evidence_windows",
    metadata,
    tenant_key(),
    sa.Column("space_id", uuid_type, primary_key=True),
    sa.Column("category", sa.Text, primary_key=True),
    counter("epoch"),
    counter("issued"),
    counter("verified"),
    counter("confirmed"),
    scoped(),
)
members = sa.Table(
    "tenant_gate_members",
    metadata,
    tenant_key(),
    sa.Column("space_id", uuid_type, primary_key=True),
    sa.Column("category", sa.Text, primary_key=True),
    sa.Column("partition", sa.String(36), primary_key=True),
    sa.Column("epoch", sa.BigInteger, primary_key=True),
    counter("issued"),
    counter("verified"),
    counter("confirmed"),
    counter("demand"),
    sa.Column("locally_open", sa.Boolean, nullable=False),
    counter("opened_seq"),
    counter("closed_seq"),
    counter("headroom"),
    sa.Column("reason", sa.String(32)),
    counter("policy_revision"),
    scoped(),
)
sa.Index(
    "tenant_gate_ranking",
    members.c.tenant_id,
    members.c.locally_open,
    members.c.opened_seq,
    members.c.space_id,
)
# Lightweight DML projection leaves the historical decisions model used by old revisions intact.
receipt = sa.table(
    "decisions",
    sa.column("tenant_id", uuid_type),
    sa.column("receipt_id", uuid_type),
    sa.column("tenant_policy_revision", sa.BigInteger),
    sa.column("authorization_tier", sa.String(8)),
    sa.column("budget_day", sa.Date),
    sa.column("local_candidate_tier", sa.String(8)),
    sa.column("score_response", json_type),
)
