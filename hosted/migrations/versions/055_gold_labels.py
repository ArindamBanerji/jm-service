"""Persist expert gold decisions separately from scorer predictions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "055_gold_labels"
down_revision = "054_tier_entitlements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uid = sa.UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
    op.create_table(
        "gold_decisions",
        sa.Column("receipt_id", uid, primary_key=True),
        sa.Column("tenant_id", uid, nullable=False),
        sa.Column("space_id", uid, nullable=False),
        sa.Column("reference_id", sa.String(64), nullable=False),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("factors", JSONB().with_variant(sa.JSON(), "sqlite")),
        sa.Column("is_gold", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("quality", sa.Float, nullable=False, server_default=sa.text("1")),
        sa.Column("epoch", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("embedding", sa.LargeBinary),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("space_id", "reference_id"),
        sa.CheckConstraint("is_gold AND quality=1"),
    )
    op.create_index(
        "gold_gate_window", "gold_decisions", ["space_id", "category", "scored_at", "receipt_id"]
    )
    op.add_column("decisions", sa.Column("label_embedding", sa.LargeBinary))


def downgrade() -> None:
    op.drop_column("decisions", "label_embedding")
    op.drop_table("gold_decisions")
