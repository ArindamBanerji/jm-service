"""Share rate budgets across tenant keys and reserve remote checkout operations."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "018_tenant_admission"
down_revision = "017_billing_reconciliation"
branch_labels = None
depends_on = None
uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")


def upgrade():
    collision = op.get_bind().execute(sa.text(
        "SELECT 1 FROM tenants GROUP BY lower(trim(email)) HAVING count(*) > 1 LIMIT 1"
    )).first()
    if collision:
        raise RuntimeError("Resolve duplicate canonical tenant emails before migration 018")
    op.execute("UPDATE tenants SET email=lower(trim(email)) WHERE email<>lower(trim(email))")
    op.create_index("uq_tenant_email_folded", "tenants", [sa.text("lower(email)")], unique=True)
    op.create_table("tenant_minute_usage",
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id"), primary_key=True),
        sa.Column("minute", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("used", sa.Integer, nullable=False),
        sa.CheckConstraint("used>=0", name="ck_tenant_minute_usage"))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("LOCK TABLE rate_windows IN ACCESS EXCLUSIVE MODE")
    op.execute("""INSERT INTO tenant_minute_usage (tenant_id, minute, used)
        SELECT k.tenant_id, w.minute, SUM(w.used) FROM rate_windows w
        JOIN api_keys k ON k.id = w.key_id GROUP BY k.tenant_id, w.minute""")
    op.drop_table("rate_windows")
    op.rename_table("tenant_minute_usage", "rate_windows")
    op.create_index("rate_windows_minute", "rate_windows", ["minute"])
    op.create_index("public_rate_windows_minute", "public_rate_windows", ["minute"])
    for name, datatype in (("checkout_operation_id", uuid_type), ("checkout_url", sa.Text()),
                           ("checkout_transaction_id", sa.Text())):
        op.add_column("billing_accounts", sa.Column(name, datatype))
    # Reserve the previously issued link on an upgrade with outstanding checkouts.
    op.execute("""UPDATE billing_accounts SET checkout_transaction_id=(
        SELECT i.transaction_id FROM checkout_intents i WHERE i.tenant_id=billing_accounts.tenant_id
        ORDER BY i.created_at DESC, i.transaction_id DESC LIMIT 1)
        WHERE account_status='pending_checkout'""")
    op.create_table("retired_subscriptions", sa.Column("subscription_id", sa.Text, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id"), nullable=False))
    op.create_index("retired_subscriptions_tenant", "retired_subscriptions", ["tenant_id"])
    op.execute("""INSERT INTO retired_subscriptions (tenant_id, subscription_id)
        SELECT tenant_id, paddle_subscription_id FROM billing_accounts
        WHERE account_status='canceled' AND paddle_subscription_id IS NOT NULL""")
    op.execute("""UPDATE billing_accounts SET paddle_subscription_id=NULL
        WHERE account_status='canceled'""")


def downgrade():
    # Older binaries can remember only one subscription on an account. Refuse
    # rollback when the intent journal could not preserve an archived binding.
    bind = op.get_bind()
    missing_history = bind.execute(sa.text("""SELECT 1 FROM retired_subscriptions r
        WHERE NOT EXISTS (SELECT 1 FROM checkout_intents i WHERE i.tenant_id=r.tenant_id
                          AND i.subscription_id=r.subscription_id) LIMIT 1""")).first()
    pending = bind.execute(sa.text("""SELECT 1 FROM billing_accounts
        WHERE checkout_operation_id IS NOT NULL LIMIT 1""")).first()
    if missing_history or pending:
        raise RuntimeError("Reconcile checkout reservations and historical subscriptions before downgrade")
    op.drop_table("retired_subscriptions")
    op.drop_index("uq_tenant_email_folded", table_name="tenants")
    # Per-key attribution cannot be recovered from a shared budget. Preserve
    # each tenant's total on its first key for any still-relevant minute.
    op.create_table("key_minute_usage",
        sa.Column("key_id", uuid_type, sa.ForeignKey("api_keys.id"), primary_key=True),
        sa.Column("minute", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("used", sa.Integer, nullable=False),
        sa.CheckConstraint("used>=0", name="ck_rate_used"))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("LOCK TABLE rate_windows IN ACCESS EXCLUSIVE MODE")
    op.execute("""INSERT INTO key_minute_usage (key_id, minute, used)
        SELECT (SELECT k.id FROM api_keys k WHERE k.tenant_id=w.tenant_id ORDER BY k.id LIMIT 1),
               w.minute, w.used FROM rate_windows w
        WHERE EXISTS (SELECT 1 FROM api_keys k WHERE k.tenant_id=w.tenant_id)""")
    op.drop_table("rate_windows")
    op.rename_table("key_minute_usage", "rate_windows")
    op.drop_index("public_rate_windows_minute", table_name="public_rate_windows")
    for name in ("checkout_transaction_id", "checkout_url", "checkout_operation_id"):
        op.drop_column("billing_accounts", name)
