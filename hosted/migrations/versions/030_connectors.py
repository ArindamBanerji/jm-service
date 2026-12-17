"""Add connector configuration, event inbox and resolution candidates."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "030_connectors"
down_revision = "029_tenant_conservation"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = JSONB().with_variant(sa.JSON(), "sqlite")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    """Create the provider-neutral connector intake and review tables."""
    op.create_table(
        "connector_config",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE")),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False, server_default=sa.text("'mock'")),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("config", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("cursor", sa.String(512)),
        sa.Column("last_poll_at", timestamp),
        sa.Column("error_count", sa.BigInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "space_id", "provider", name="uq_connector_config_scope"),
        sa.CheckConstraint("mode IN ('mock','live')", name="ck_connector_config_mode"),
        sa.CheckConstraint("status IN ('active','paused','error')", name="ck_connector_config_status"),
    )
    op.create_index(
        "connector_config_tenant_page",
        "connector_config",
        ["tenant_id", "space_id", "id"],
    )

    op.create_table(
        "connector_events",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("connector_id", uuid_type, sa.ForeignKey("connector_config.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE")),
        sa.Column("event_key", sa.String(512), nullable=False),
        sa.Column("source_id", sa.String(256), nullable=False),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("occurred_at", timestamp),
        sa.Column("admitted_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'received'")),
        sa.Column("error", sa.String(1024)),
        sa.UniqueConstraint("connector_id", "event_key", name="uq_connector_event_key"),
        sa.CheckConstraint(
            "status IN ('received','processed','failed','duplicate')",
            name="ck_connector_event_status",
        ),
    )
    op.create_index(
        "connector_events_scope_page",
        "connector_events",
        ["tenant_id", "space_id", "admitted_at", "id"],
    )
    op.create_index(
        "connector_events_status_page",
        "connector_events",
        ["connector_id", "status", "admitted_at"],
    )

    op.create_table(
        "resolution_candidates",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE")),
        sa.Column(
            "connector_event_id",
            uuid_type,
            sa.ForeignKey("connector_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_entity_id", sa.String(256), nullable=False),
        sa.Column(
            "candidate_entity_id",
            uuid_type,
            sa.ForeignKey("entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("match_method", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", timestamp),
        sa.UniqueConstraint(
            "connector_event_id",
            "source_entity_id",
            "candidate_entity_id",
            name="uq_resolution_candidate",
        ),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_resolution_confidence"),
        sa.CheckConstraint(
            "status IN ('pending','accepted','rejected')",
            name="ck_resolution_candidate_status",
        ),
    )
    op.create_index(
        "resolution_candidates_review_page",
        "resolution_candidates",
        ["tenant_id", "space_id", "status", "created_at", "id"],
    )


def downgrade() -> None:
    """Drop connector-owned objects in reverse dependency order."""
    bind = op.get_bind()
    for name in ('resolution_candidates', 'connector_events', 'connector_config'):
        if bind.scalar(sa.select(sa.literal(1)).select_from(sa.table(name)).limit(1)):
            raise RuntimeError(f"Archive and drain {name} before downgrade")
    op.drop_index("resolution_candidates_review_page", table_name="resolution_candidates")
    op.drop_table("resolution_candidates")
    op.drop_index("connector_events_status_page", table_name="connector_events")
    op.drop_index("connector_events_scope_page", table_name="connector_events")
    op.drop_table("connector_events")
    op.drop_index("connector_config_tenant_page", table_name="connector_config")
    op.drop_table("connector_config")
