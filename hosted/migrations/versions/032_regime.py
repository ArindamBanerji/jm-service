"""Store detected regimes and qualification attempts."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "032_regime"
down_revision = "031_feedback"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = JSONB().with_variant(sa.JSON(), "sqlite")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "regime_events",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("detected_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("regime_type", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default=sa.text("'medium'")),
        sa.Column("evidence", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("resolved_at", timestamp),
        sa.Column("resolution", sa.String(16)),
        sa.Column("category", sa.String(128)),
        sa.CheckConstraint(
            "regime_type IN ('feature_shift','action_distribution_shift','accuracy_drop','source_change')",
            name="ck_regime_event_type"),
        sa.CheckConstraint("severity IN ('low','medium','high')", name="ck_regime_event_severity"),
        sa.CheckConstraint("resolution IS NULL OR resolution IN ('adapted','reverted','acknowledged')",
                           name="ck_regime_event_resolution"),
    )
    op.create_index("regime_events_scope_page", "regime_events",
                    ["tenant_id", "space_id", "detected_at", "id"])
    op.create_index("regime_events_pending", "regime_events", ["tenant_id", "space_id", "resolved_at"])
    op.create_table(
        "qualification_records",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("qualification_type", sa.String(16), nullable=False),
        sa.Column("started_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", timestamp),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'running'")),
        sa.Column("metrics", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.CheckConstraint("qualification_type IN ('initial','periodic','post_regime')",
                           name="ck_qualification_type"),
        sa.CheckConstraint("status IN ('running','passed','failed','expired')", name="ck_qualification_status"),
    )
    op.create_index("qualification_scope_page", "qualification_records",
                    ["tenant_id", "space_id", "started_at", "id"])


def downgrade() -> None:
    bind = op.get_bind()
    for name in ('qualification_records', 'regime_events'):
        if bind.scalar(sa.select(sa.literal(1)).select_from(sa.table(name)).limit(1)):
            raise RuntimeError(f"Archive and drain {name} before downgrade")
    op.drop_index("qualification_scope_page", table_name="qualification_records")
    op.drop_table("qualification_records")
    op.drop_index("regime_events_pending", table_name="regime_events")
    op.drop_index("regime_events_scope_page", table_name="regime_events")
    op.drop_table("regime_events")
