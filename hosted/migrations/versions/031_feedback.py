"""Add conservation-gated expert and implicit feedback storage."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "031_feedback"
down_revision = "030_connectors"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = JSONB().with_variant(sa.JSON(), "sqlite")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "feedback_config",
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("implicit_weight", sa.Float, nullable=False, server_default=sa.text("0.3")),
        sa.Column("explicit_weight", sa.Float, nullable=False, server_default=sa.text("1.0")),
        sa.Column("min_feedback_before_update", sa.Integer, nullable=False, server_default=sa.text("5")),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("tenant_id", "space_id", name="pk_feedback_config"),
        sa.CheckConstraint("implicit_weight >= 0 AND implicit_weight <= 1", name="ck_feedback_implicit_weight"),
        sa.CheckConstraint("explicit_weight >= 0 AND explicit_weight <= 1", name="ck_feedback_explicit_weight"),
        sa.CheckConstraint("min_feedback_before_update >= 1", name="ck_feedback_min_count"),
    )
    op.create_index("feedback_config_space_page", "feedback_config", ["tenant_id", "space_id"])
    op.create_table(
        "feedback_events",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("receipt_id", uuid_type, sa.ForeignKey("decisions.receipt_id", ondelete="CASCADE"), nullable=False),
        sa.Column("feedback_type", sa.String(32), nullable=False),
        sa.Column("preferred_action", sa.String(128), nullable=False),
        sa.Column("rejected_action", sa.String(128)),
        sa.Column("weight", sa.Float, nullable=False),
        sa.Column("context", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("applied", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("feedback_type IN ('explicit_correction','implicit_accept','implicit_override')",
                           name="ck_feedback_type"),
        sa.CheckConstraint("weight >= 0 AND weight <= 1", name="ck_feedback_weight"),
    )
    op.create_index("feedback_events_scope_page", "feedback_events",
                    ["tenant_id", "space_id", "created_at", "id"])
    op.create_index("feedback_events_receipt", "feedback_events", ["tenant_id", "receipt_id"])


def downgrade() -> None:
    bind = op.get_bind()
    for name in ('feedback_events', 'feedback_config'):
        if bind.scalar(sa.select(sa.literal(1)).select_from(sa.table(name)).limit(1)):
            raise RuntimeError(f"Archive and drain {name} before downgrade")
    op.drop_index("feedback_events_receipt", table_name="feedback_events")
    op.drop_index("feedback_events_scope_page", table_name="feedback_events")
    op.drop_table("feedback_events")
    op.drop_index("feedback_config_space_page", table_name="feedback_config")
    op.drop_table("feedback_config")
