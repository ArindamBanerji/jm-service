"""Space-approved extractor registrations and bound credential envelopes."""

from alembic import op
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "048_extractor_registry"
down_revision = "047_expertise_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid_type = UUID(as_uuid=False).with_variant(String(36), "sqlite")
    json_type = JSONB().with_variant(JSON(), "sqlite")
    timestamp = DateTime(timezone=True)
    op.create_table(
        "extractor_registrations",
        Column("id", uuid_type, primary_key=True),
        Column("tenant_id", uuid_type, nullable=False),
        Column("space_id", uuid_type, nullable=False),
        Column("name", String(64), nullable=False),
        Column("config_json", json_type, nullable=False),
        Column("approved_spaces", json_type, nullable=False),
        Column("revision", Integer, nullable=False),
        Column("enabled", Boolean, nullable=False),
        Column("created_at", timestamp, nullable=False),
        Column("updated_at", timestamp, nullable=False),
        ForeignKeyConstraint(
            ["tenant_id", "space_id"],
            ["spaces.tenant_id", "spaces.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "name"),
        UniqueConstraint("tenant_id", "space_id", "id"),
    )
    op.create_table(
        "extractor_credentials",
        Column("id", uuid_type, primary_key=True),
        Column("tenant_id", uuid_type, nullable=False),
        Column("space_id", uuid_type, nullable=False),
        Column("registration_id", uuid_type, nullable=False, unique=True),
        Column("credential_ref", uuid_type, nullable=False),
        Column("destination_bound", Text, nullable=False),
        Column("encrypted_value", LargeBinary),
        Column("rotation_at", timestamp, nullable=False),
        Column("revoked_at", timestamp),
        ForeignKeyConstraint(
            ["tenant_id", "space_id", "registration_id"],
            [
                "extractor_registrations.tenant_id",
                "extractor_registrations.space_id",
                "extractor_registrations.id",
            ],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("extractor_credentials")
    op.drop_table("extractor_registrations")
