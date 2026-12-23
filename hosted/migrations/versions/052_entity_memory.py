"""Add additive per-entity quality memory and receipt binding."""
import sqlalchemy as sa
from alembic import op

revision = "052_entity_memory"
down_revision = "051_scan_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    space_id_type = sa.UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
    op.create_table(
        "entity_memory",
        sa.Column("space_id", space_id_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sum_quality", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("sum_quality_sq", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("last_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("space_id", "entity_id"),
    )
    op.add_column("decisions", sa.Column("entity_memory_id", sa.Text()))


def downgrade() -> None:
    op.drop_column("decisions", "entity_memory_id")
    op.drop_table("entity_memory")
