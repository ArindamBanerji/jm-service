"""Attribute new corrections and index the expert history read."""
from alembic import op
import sqlalchemy as sa

revision = "042_expert_reviews"
down_revision = "041_space_created_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("feedback_events", sa.Column("reviewer_id", sa.String(64)))
    op.add_column("feedback_events", sa.Column("score_delta", sa.Float()))
    op.create_index("feedback_reviewer_history", "feedback_events",
                    ["tenant_id", "space_id", "reviewer_id", "created_at", "id"])


def downgrade() -> None:
    op.drop_index("feedback_reviewer_history", table_name="feedback_events")
    op.drop_column("feedback_events", "score_delta")
    op.drop_column("feedback_events", "reviewer_id")
