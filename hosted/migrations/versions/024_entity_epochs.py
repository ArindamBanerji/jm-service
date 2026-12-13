"""Add immutable entity epochs, checkpoints and final-observation hooks."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "024_entity_epochs"
down_revision = "023_agent_attribution"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = sa.JSON().with_variant(JSONB(), "postgresql")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("decisions", sa.Column("epoch", sa.Integer, nullable=False, server_default=sa.text("0")))
    op.add_column("decisions", sa.Column("epoch_id", uuid_type))
    op.add_column("observations", sa.Column("epoch", sa.Integer, nullable=False, server_default=sa.text("0")))
    op.create_table(
        "entity_epochs",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("epoch", sa.Integer, nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("geometry_hash", sa.String(64), nullable=False),
        sa.Column("categories", json_type, nullable=False), sa.Column("actions", json_type, nullable=False),
        sa.Column("factors", json_type, nullable=False), sa.Column("expressions", json_type, nullable=False),
        sa.Column("prior", json_type, nullable=False), sa.Column("parent_epoch", sa.Integer),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("activated_at", timestamp),
        sa.UniqueConstraint("space_id", "epoch", name="uq_entity_epoch"),
        sa.CheckConstraint("state IN ('draft','active','retired')", name="ck_entity_epoch_state"),
        sa.CheckConstraint("epoch>=0", name="ck_entity_epoch_number"),
    )
    op.create_index("entity_epochs_space_page", "entity_epochs", ["space_id", "epoch"])
    op.create_index("entity_epochs_active", "entity_epochs", ["space_id"], unique=True,
                    postgresql_where=sa.text("state = 'active'"), sqlite_where=sa.text("state = 'active'"))
    op.create_table(
        "entity_checkpoints",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("epoch", sa.Integer, nullable=False), sa.Column("geometry_hash", sa.String(64), nullable=False),
        sa.Column("state", json_type, nullable=False), sa.Column("mac", sa.String(64), nullable=False),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("space_id", "epoch", name="uq_entity_checkpoint"),
    )
    op.create_index("entity_checkpoints_space_epoch", "entity_checkpoints", ["space_id", "epoch"])
    op.create_table(
        "entity_hooks",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", uuid_type, sa.ForeignKey("entities.id", ondelete="CASCADE")),
        sa.Column("epoch", sa.Integer, nullable=False), sa.Column("hook_type", sa.String(64), nullable=False),
        sa.Column("source_receipt_id", uuid_type, sa.ForeignKey("decisions.receipt_id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_observation_id", uuid_type, sa.ForeignKey("observations.id", ondelete="CASCADE")),
        sa.Column("source_watermark", timestamp), sa.Column("payload", json_type, nullable=False),
        sa.Column("applies_to_epoch", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("space_id", "source_receipt_id", "hook_type", name="uq_entity_hook_receipt_type"),
    )
    op.create_index("entity_hooks_entity_page", "entity_hooks", ["entity_id", "created_at", "id"])
    op.create_index("entity_hooks_space_epoch", "entity_hooks", ["space_id", "epoch", "id"])


def downgrade() -> None:
    op.drop_index("entity_hooks_space_epoch", table_name="entity_hooks")
    op.drop_index("entity_hooks_entity_page", table_name="entity_hooks")
    op.drop_table("entity_hooks")
    op.drop_index("entity_checkpoints_space_epoch", table_name="entity_checkpoints")
    op.drop_table("entity_checkpoints")
    op.drop_index("entity_epochs_active", table_name="entity_epochs")
    op.drop_index("entity_epochs_space_page", table_name="entity_epochs")
    op.drop_table("entity_epochs")
    op.drop_column("observations", "epoch")
    op.drop_column("decisions", "epoch_id")
    op.drop_column("decisions", "epoch")
