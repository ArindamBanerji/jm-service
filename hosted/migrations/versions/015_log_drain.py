"""Store Railway log drain entries with a received-time index."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "015_log_drain"
down_revision = "014_ip_allowlist"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("log_entries",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("severity", sa.Text()), sa.Column("message", sa.Text(), nullable=False),
        sa.Column("service", sa.Text()), sa.Column("deployment_id", sa.Text()),
        sa.Column("raw", JSONB().with_variant(sa.JSON(), "sqlite")))
    op.create_index("idx_log_entries_received", "log_entries", [sa.text("received_at DESC")])


def downgrade() -> None:
    op.drop_index("idx_log_entries_received", table_name="log_entries")
    op.drop_table("log_entries")
