"""Short-lived encrypted expertise previews and daily reservations."""

from alembic import op
from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    JSON,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "045_expertise_scans"
down_revision = "044_expertise_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid_type = UUID(as_uuid=False).with_variant(String(36), "sqlite")
    json_type = JSONB().with_variant(JSON(), "sqlite")
    timestamp = DateTime(timezone=True)
    op.create_table(
        "expertise_scans",
        Column("id", uuid_type, primary_key=True),
        Column("tenant_id", uuid_type, nullable=False),
        Column("space_id", uuid_type, nullable=False),
        Column("request_key", uuid_type),
        Column("digest", String(64), nullable=False),
        Column("day", Date, nullable=False),
        Column("expires_at", timestamp, nullable=False),
        Column("status", String(12), nullable=False),
        Column("payload", json_type),
        ForeignKeyConstraint(
            ["tenant_id", "space_id"],
            ["spaces.tenant_id", "spaces.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "space_id", "request_key"),
    )
    op.create_index("expertise_scan_day", "expertise_scans", ["space_id", "day"])
    op.create_index("expertise_scan_expiry", "expertise_scans", ["expires_at"])


def downgrade() -> None:
    op.drop_table("expertise_scans")
