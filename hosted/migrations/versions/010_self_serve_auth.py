"""Self-serve recovery credentials and durable public endpoint rate limits."""
from alembic import op
import sqlalchemy as sa

revision = "010_self_serve_auth"
down_revision = "009_ledger_advisory_fence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("recovery_token_hash", sa.String(64), nullable=True))
    op.add_column("tenants", sa.Column("recovery_token_expires", sa.DateTime(timezone=True), nullable=True))
    op.create_table("public_rate_windows",
        sa.Column("route", sa.String(64), nullable=False),
        sa.Column("ip_hash", sa.String(64), nullable=False),
        sa.Column("minute", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("route", "ip_hash", "minute"),
        sa.CheckConstraint("used>0", name="ck_public_rate_used"))


def downgrade() -> None:
    op.drop_table("public_rate_windows")
    op.drop_column("tenants", "recovery_token_expires")
    op.drop_column("tenants", "recovery_token_hash")
