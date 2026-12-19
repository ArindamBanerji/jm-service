"""Persist measured, receipt-bound quality for exact retrieval."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "036_brain_records"
down_revision = "035_entity_erasure_barriers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uid = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
    op.create_table(
        "jm_brain_records",
        sa.Column("id", uid, primary_key=True),
        sa.Column("tenant_id", uid, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uid, nullable=False),
        sa.Column("receipt_id", uid, nullable=False),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("factors", JSONB().with_variant(sa.JSON(), "sqlite"), nullable=False),
        sa.Column("executed_action", sa.Text, nullable=False),
        sa.Column("outcome_quality", sa.Float, nullable=False),
        sa.Column("outcome_schema", sa.Text, nullable=False),
        sa.Column("epoch", sa.Integer, nullable=False),
        sa.Column("partition", uid),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "receipt_id"], ["decisions.tenant_id", "decisions.receipt_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "space_id", "receipt_id", name="uq_brain_receipt"),
        sa.CheckConstraint("outcome_quality BETWEEN 0 AND 1", name="ck_brain_quality"),
    )
    op.create_index("ix_brain_scope", "jm_brain_records", ["tenant_id", "space_id", "category", "epoch", "partition"])


def downgrade() -> None:
    op.drop_table("jm_brain_records")
