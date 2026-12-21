"""Select the space scorer and fence evidence from a previous scorer."""
from alembic import op
import sqlalchemy as sa

revision = "043_scorer_type"
down_revision = "042_expert_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("spaces", sa.Column("scorer_type", sa.String(7), nullable=False, server_default="profile"))
    op.add_column("spaces", sa.Column("prototypes_per_category", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("spaces", sa.Column("scorer_reset_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT 1 FROM spaces WHERE scorer_type <> 'profile' OR scorer_reset_at IS NOT NULL LIMIT 1")):
        raise RuntimeError("Cannot downgrade spaces with multi-prototype checkpoints or reset evidence boundaries")
    for column in ("scorer_reset_at", "prototypes_per_category", "scorer_type"):
        op.drop_column("spaces", column)
