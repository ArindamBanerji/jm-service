"""Billing spend guardrails and final settlement reason."""
from alembic import op
import sqlalchemy as sa

revision = "008_billing_guardrails"
down_revision = "007_ledger_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("billing_accounts", sa.Column("spend_cap_usd", sa.Numeric(12, 2), nullable=True, server_default="50.00"))
    op.add_column("billing_accounts", sa.Column("spend_cap_alert_pct", sa.Numeric(5, 4), nullable=False, server_default="0.80"))
    with op.batch_alter_table("billing_accounts") as batch:
        batch.create_check_constraint("ck_spend_cap", "spend_cap_usd IS NULL OR spend_cap_usd >= 0")
        batch.create_check_constraint("ck_spend_cap_alert", "spend_cap_alert_pct > 0 AND spend_cap_alert_pct <= 1")
    op.add_column("billing_batches", sa.Column("writeoff_reason", sa.Text(), nullable=True))
    op.add_column("billing_batches", sa.Column("writeoff_usd", sa.Numeric(12, 8), nullable=True))
    op.add_column("billing_batches", sa.Column("cancellation_event_id", sa.Text(), nullable=True))
    with op.batch_alter_table("billing_batches") as batch:
        batch.create_check_constraint("ck_batch_writeoff", "writeoff_usd IS NULL OR writeoff_usd >= 0")
        batch.create_foreign_key("fk_batch_cancellation_event", "billing_events",
                                 ["cancellation_event_id"], ["provider_event_id"])


def downgrade() -> None:
    with op.batch_alter_table("billing_batches") as batch:
        batch.drop_constraint("fk_batch_cancellation_event", type_="foreignkey")
        batch.drop_constraint("ck_batch_writeoff", type_="check")
        batch.drop_column("cancellation_event_id")
        batch.drop_column("writeoff_usd")
        batch.drop_column("writeoff_reason")
    with op.batch_alter_table("billing_accounts") as batch:
        batch.drop_constraint("ck_spend_cap_alert", type_="check")
        batch.drop_constraint("ck_spend_cap", type_="check")
        batch.drop_column("spend_cap_alert_pct")
        batch.drop_column("spend_cap_usd")
