from migrations.schema import create, drop
revision = "004_usage"
down_revision = "003_webhooks"
branch_labels = None
depends_on = None
TABLES = ("billing_accounts", "monthly_usage", "billing_events", "meter_outbox", "billing_batches")
def upgrade() -> None:
    create(TABLES, legacy_plans=True, excluded={
        "billing_events": {"next_attempt_at", "attempts", "review_required", "billing_events_due"},
        "billing_accounts": {"paddle_cancel_at", "paddle_schedule_seen_at", "checkout_operation_id", "checkout_url", "checkout_transaction_id", "spend_cap_usd", "spend_cap_alert_pct", "allowed_cidrs", "ck_spend_cap", "ck_spend_cap_alert"},
        "billing_batches": {"writeoff_reason", "writeoff_usd", "cancellation_event_id", "ck_batch_writeoff"},
    })
def downgrade() -> None: drop(TABLES)
