"""Reference-only leased jobs, TTL-bound encrypted sources and scan accounting."""

from alembic import op
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "049_brain_jobs"
down_revision = "048_extractor_registry"
branch_labels = None
depends_on = None
metadata = MetaData()
uuid_type = UUID(as_uuid=False).with_variant(String(36), "sqlite")
json_type = JSONB().with_variant(JSON(), "sqlite")
timestamp = DateTime(timezone=True)
Table("tenants", metadata, Column("id", uuid_type))
Table("spaces", metadata, Column("tenant_id", uuid_type), Column("id", uuid_type))

brain_jobs = Table(
    "brain_jobs",
    metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type),
    Column("job_type", String(32), nullable=False),
    Column("payload", json_type, nullable=False, server_default="{}"),
    Column("priority", Integer, nullable=False, server_default="5"),
    Column("status", String(12), nullable=False, server_default="pending"),
    Column("dedup_key", String(256), unique=True),
    Column("run_at", timestamp, nullable=False, server_default=func.now()),
    Column("started_at", timestamp),
    Column("completed_at", timestamp),
    Column("heartbeat_at", timestamp),
    Column("lease_token", uuid_type),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("max_attempts", Integer, nullable=False, server_default="3"),
    Column("error", String(64)),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("adapter", String(16)),
    Column("period", Date),
    Column("source_ref", uuid_type),
    Column("source_version", Integer),
    Column("source_hash", String(64)),
    Column("input_digest", String(64)),
    Column("context_hash", String(64)),
    Column("expires_at", timestamp),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"),
    CheckConstraint("status IN ('pending','running','done','failed')"),
    CheckConstraint("attempts >= 0 AND max_attempts > 0"),
)
Index(
    "brain_jobs_pending",
    brain_jobs.c.run_at,
    brain_jobs.c.priority,
    postgresql_where=brain_jobs.c.status == "pending",
    sqlite_where=brain_jobs.c.status == "pending",
)
Index("brain_jobs_active", brain_jobs.c.status, brain_jobs.c.tenant_id, brain_jobs.c.adapter)
Index(
    "brain_jobs_source",
    brain_jobs.c.tenant_id,
    brain_jobs.c.space_id,
    brain_jobs.c.source_ref,
    brain_jobs.c.source_version,
)

brain_sources = Table(
    "brain_sources",
    metadata,
    Column("id", uuid_type, ForeignKey("brain_jobs.id", ondelete="CASCADE"), primary_key=True),
    Column("tenant_id", uuid_type, nullable=False),
    Column("space_id", uuid_type, nullable=False),
    Column("envelope", json_type, nullable=False),
    Column("expires_at", timestamp, nullable=False),
)
Index("brain_sources_expiry", brain_sources.c.expires_at)

brain_scan_keys = Table(
    "brain_scan_keys",
    metadata,
    Column("tenant_id", uuid_type, primary_key=True),
    Column("space_id", uuid_type, primary_key=True),
    Column("request_key", uuid_type, primary_key=True),
    Column("scan_id", uuid_type, ForeignKey("brain_jobs.id", ondelete="CASCADE"), nullable=False),
)

brain_scan_budget = Table(
    "brain_scan_budget",
    metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
    Column("period", Date, primary_key=True),
    Column("used", Integer, nullable=False),
    CheckConstraint("used >= 0"),
)

brain_jobs_archive = Table(
    "brain_jobs_archive",
    metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type),
    Column("job_type", String(32), nullable=False),
    Column("status", String(12), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("completed_at", timestamp, nullable=False),
)

TABLES = (brain_jobs, brain_sources, brain_scan_keys, brain_scan_budget, brain_jobs_archive)


def upgrade() -> None:
    for table in TABLES:
        table.create(op.get_bind())


def downgrade() -> None:
    for table in reversed(TABLES):
        table.drop(op.get_bind())
