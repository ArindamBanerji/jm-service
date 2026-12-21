"""Index cohort histories by the server-issued decision timestamp."""

from alembic import op

revision = "039_cohort_index"
down_revision = "038_policy_dates"
branch_labels = None
depends_on = None
NAME = "ix_decisions_space_agent_created"


def upgrade() -> None:
    op.create_index(NAME, "decisions", ["space_id", "agent_id", "scored_at"], if_not_exists=True)


def downgrade() -> None:
    op.drop_index(NAME, table_name="decisions", if_exists=True)
