"""Immutable table definitions for the 027 branch migration."""

import sqlalchemy as sa
from jm_hosted.db.models import decisions, entities, observations, spaces, json_type, timestamp, uuid_type

metadata = sa.MetaData()


# Refer to existing tables without registering branch tables in the shared model.
def scope() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", "space_id"], [spaces.c.tenant_id, spaces.c.id], ondelete="CASCADE"
    )


rules = sa.Table(
    "propagation_rules",
    metadata,
    sa.Column("space_id", uuid_type, primary_key=True),
    sa.Column("id", uuid_type, primary_key=True),
    sa.Column("version", sa.Integer, primary_key=True),
    sa.Column("tenant_id", uuid_type, nullable=False),
    sa.Column("source_type", sa.String(64), nullable=False),
    sa.Column("source_field", sa.String(64), nullable=False),
    sa.Column("target_type", sa.String(64), nullable=False),
    sa.Column("target_field", sa.String(64), nullable=False),
    sa.Column("definition", json_type, nullable=False),
    sa.Column("author", sa.Text, nullable=False),
    sa.Column("enabled", sa.Boolean, nullable=False),
    sa.Column("created_at", timestamp, server_default=sa.func.now()),
    sa.Column("retired_at", timestamp),
    scope(),
)
sa.Index("propagation_derived_field", rules.c.space_id, rules.c.target_type, rules.c.target_field)
sa.Index(
    "propagation_trigger",
    rules.c.space_id,
    rules.c.enabled,
    rules.c.source_type,
    rules.c.source_field,
    rules.c.id,
)
sa.Index(
    "propagation_active_version",
    rules.c.space_id,
    rules.c.id,
    unique=True,
    sqlite_where=rules.c.enabled.is_(True),
    postgresql_where=rules.c.enabled.is_(True),
)

work = sa.Table(
    "propagation_work",
    metadata,
    sa.Column("id", uuid_type, sa.ForeignKey(observations.c.id, ondelete="CASCADE"), primary_key=True),
    sa.Column(
        "receipt_id", uuid_type, sa.ForeignKey(decisions.c.receipt_id, ondelete="CASCADE"), nullable=False
    ),
    sa.Column("tenant_id", uuid_type, nullable=False),
    sa.Column("space_id", uuid_type, nullable=False),
    sa.Column("root", uuid_type, sa.ForeignKey(entities.c.id, ondelete="CASCADE"), nullable=False),
    sa.Column("epoch", sa.BigInteger, nullable=False),
    sa.Column("observed_at", timestamp, nullable=False),
    sa.Column("source_revision", sa.BigInteger, nullable=False),
    sa.Column("overflow", sa.Boolean, nullable=False),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("cursor", sa.Integer, nullable=False, default=0),
    sa.Column("attempts", sa.Integer, nullable=False, default=0),
    sa.Column("lease_token", uuid_type),
    sa.Column("due_at", timestamp, nullable=False),
    scope(),
    sa.UniqueConstraint("space_id", "id"),
)
sa.Index("propagation_due", work.c.status, work.c.due_at, work.c.id)
sa.Index("propagation_root", work.c.space_id, work.c.root)
effects = sa.Table(
    "propagation_effects",
    metadata,
    sa.Column("event", uuid_type, primary_key=True),
    sa.Column("seq", sa.Integer, primary_key=True),
    sa.Column("space_id", uuid_type, nullable=False),
    sa.Column("rule", uuid_type, nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("source", uuid_type, nullable=False),
    sa.Column("target", uuid_type, nullable=False),
    sa.Column("field", sa.String(64), nullable=False),
    sa.Column("edge", uuid_type, nullable=False),
    sa.Column("parent", sa.Integer),
    sa.Column("depth", sa.Integer, nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("payload", json_type, nullable=False),
    sa.ForeignKeyConstraint(["space_id", "event"], [work.c.space_id, work.c.id], ondelete="CASCADE"),
    sa.ForeignKeyConstraint(["space_id", "rule", "version"], [rules.c.space_id, rules.c.id, rules.c.version]),
    sa.UniqueConstraint("event", "rule", "version", "target", "field"),
)
sa.Index("propagation_reverse_source", effects.c.space_id, effects.c.source, effects.c.event)
sa.Index("propagation_target_field", effects.c.space_id, effects.c.target, effects.c.field, effects.c.status)

# Aggregate state is sealed with the tenant key. Online work reads one cell
# per derived coordinate. Reverse-lineage repair reconstructs it on erasure.
cells = sa.Table(
    "propagation_cells",
    metadata,
    sa.Column("space_id", uuid_type, sa.ForeignKey(spaces.c.id, ondelete="CASCADE"), primary_key=True),
    sa.Column("target", uuid_type, sa.ForeignKey(entities.c.id, ondelete="CASCADE"), primary_key=True),
    sa.Column("field", sa.String(64), primary_key=True),
    sa.Column("summary", json_type, nullable=False),
)
