"""Index each category's newest issuances for bounded conservation reads."""
from alembic import op
import sqlalchemy as sa

revision = "016_gate_window_index"
down_revision = "015_log_drain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("decisions_gate_window", "decisions",
                    ["space_id", "category", sa.text("scored_at DESC"), sa.text("receipt_id DESC")],
                    if_not_exists=True)


def downgrade() -> None:
    op.drop_index("decisions_gate_window", table_name="decisions")
