"""Distinguish Paddle-confirmed cancellation dates from legacy local schedules."""
import sqlalchemy as sa
from alembic import op

revision = "058_confirmed_cancellation"
down_revision = "057_account_rotation"


def upgrade() -> None:
    op.add_column("billing_accounts", sa.Column("paddle_cancel_at", sa.DateTime(timezone=True)))
    op.add_column("billing_accounts", sa.Column("paddle_schedule_seen_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("billing_accounts", "paddle_schedule_seen_at")
    op.drop_column("billing_accounts", "paddle_cancel_at")
