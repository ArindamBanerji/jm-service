"""Optional tenant IP allowlist on billing accounts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY

revision = "014_ip_allowlist"
down_revision = "013_space_deletion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("billing_accounts") as batch:
        batch.add_column(sa.Column("allowed_cidrs", ARRAY(sa.Text()).with_variant(sa.JSON(), "sqlite")))


def downgrade() -> None:
    with op.batch_alter_table("billing_accounts") as batch:
        batch.drop_column("allowed_cidrs")
