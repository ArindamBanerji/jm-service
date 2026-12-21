"""Keep hint-only evidence separate from canonical observations."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "047_expertise_reviews"
down_revision = "046_expertise_hints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uid = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
    op.create_table(
        "expertise_reviews",
        sa.Column("id", uid, primary_key=True),
        sa.Column("tenant_id", uid, nullable=False),
        sa.Column("space_id", uid, nullable=False),
        sa.Column("receipt_id", uid, nullable=False),
        sa.Column("evidence_key", sa.String(64), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("final_slot", sa.String(8)),
        sa.Column("payload", JSONB().with_variant(sa.JSON(), "sqlite"), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "space_id", "receipt_id"],
            [
                "expertise_hints.tenant_id",
                "expertise_hints.space_id",
                "expertise_hints.id",
            ],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("receipt_id", "evidence_key"),
        sa.UniqueConstraint("receipt_id", "final_slot"),
    )


def downgrade() -> None:
    op.drop_table("expertise_reviews")
