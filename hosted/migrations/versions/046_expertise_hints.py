"""Isolate hint receipts, replay aliases and anonymous daily capacity."""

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
from sqlalchemy import ForeignKey, Integer

revision = "046_expertise_hints"
down_revision = "045_expertise_scans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid_type = UUID(as_uuid=False).with_variant(String(36), "sqlite")
    json_type = JSONB().with_variant(JSON(), "sqlite")
    timestamp = DateTime(timezone=True)
    op.create_table(
        "expertise_hints",
        Column("id", uuid_type, primary_key=True),
        Column("tenant_id", uuid_type, nullable=False),
        Column("space_id", uuid_type, nullable=False),
        Column(
            "entity_id",
            uuid_type,
            ForeignKey("entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        Column("source_identity", String(64), nullable=False),
        Column("content_digest", String(64), nullable=False),
        Column("day", Date, nullable=False),
        Column("expires_at", timestamp, nullable=False),
        Column("payload", json_type, nullable=False),
        ForeignKeyConstraint(
            ["tenant_id", "space_id"],
            ["spaces.tenant_id", "spaces.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "space_id", "source_identity"),
        UniqueConstraint("tenant_id", "space_id", "id"),
    )
    op.create_index(
        "expertise_hint_entity_day", "expertise_hints", ["space_id", "entity_id", "day"]
    )
    op.create_index("expertise_hint_expiry", "expertise_hints", ["expires_at"])
    op.create_table(
        "expertise_replays",
        Column("id", uuid_type, primary_key=True),
        Column("tenant_id", uuid_type, nullable=False),
        Column("space_id", uuid_type, nullable=False),
        Column("request_key", uuid_type, nullable=False),
        Column("digest", String(64), nullable=False),
        Column("receipt_id", uuid_type, nullable=False),
        ForeignKeyConstraint(
            ["tenant_id", "space_id", "receipt_id"],
            [
                "expertise_hints.tenant_id",
                "expertise_hints.space_id",
                "expertise_hints.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "space_id", "request_key"),
    )
    op.create_index("expertise_replay_receipt", "expertise_replays", ["receipt_id"])
    op.create_table(
        "expertise_dependencies",
        Column("id", uuid_type, primary_key=True),
        Column("tenant_id", uuid_type, nullable=False),
        Column("space_id", uuid_type, nullable=False),
        Column("receipt_id", uuid_type, nullable=False),
        Column(
            "entity_id",
            uuid_type,
            ForeignKey("entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        ForeignKeyConstraint(
            ["tenant_id", "space_id", "receipt_id"],
            [
                "expertise_hints.tenant_id",
                "expertise_hints.space_id",
                "expertise_hints.id",
            ],
            ondelete="CASCADE",
        ),
        UniqueConstraint("receipt_id", "entity_id"),
    )
    op.create_index(
        "expertise_dependency_subject",
        "expertise_dependencies",
        ["tenant_id", "space_id", "entity_id"],
    )
    op.create_table(
        "expertise_capacity",
        Column("id", uuid_type, primary_key=True),
        Column("tenant_id", uuid_type, nullable=False),
        Column("space_id", uuid_type, nullable=False),
        Column("day", Date, nullable=False),
        Column("used", Integer, nullable=False),
        ForeignKeyConstraint(
            ["tenant_id", "space_id"],
            ["spaces.tenant_id", "spaces.id"],
            ondelete="CASCADE",
        ),
        Column("bucket", String(36), nullable=False, server_default="space"),
        UniqueConstraint("tenant_id", "space_id", "day", "bucket"),
    )


def downgrade() -> None:
    op.drop_table("expertise_capacity")
    op.drop_table("expertise_dependencies")
    op.drop_table("expertise_replays")
    op.drop_table("expertise_hints")
