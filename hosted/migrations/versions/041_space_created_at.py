"""Record creation time for new spaces. Legacy spaces have unknown creation time."""
from alembic import op
import sqlalchemy as sa

revision = "041_space_created_at"
down_revision = "040_transfer_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("spaces", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("spaces", "created_at")
