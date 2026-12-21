"""Add half-open policy dates. Existing spaces retain unbounded coverage."""
from alembic import op
import sqlalchemy as sa

revision = "038_policy_dates"
down_revision = "037_decision_chains"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("spaces", sa.Column("effective_from", sa.Date()))
    op.add_column("spaces", sa.Column("effective_until", sa.Date()))


def downgrade() -> None:
    dated = op.get_bind().scalar(sa.text(
        "SELECT 1 FROM spaces WHERE effective_from IS NOT NULL OR effective_until IS NOT NULL LIMIT 1"))
    if dated:
        raise RuntimeError("Cannot downgrade while spaces have policy dates")
    op.drop_column("spaces", "effective_until")
    op.drop_column("spaces", "effective_from")
