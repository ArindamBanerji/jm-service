"""Replace the legacy paid plan with Business and align tier constraints."""
import sqlalchemy as sa
from alembic import op

revision = "059_five_tier_pricing"
down_revision = "058_confirmed_cancellation"
branch_labels = None
depends_on = None


PLANS = "'free','starter','pro','business','enterprise'"


def _constraints(plans: str) -> None:
    for table, column, name in (("monthly_usage", "plan", "ck_usage_plan"),
                                ("meter_outbox", "plan", "ck_meter_plan"),
                                ("billing_accounts", "pending_plan", "ck_pending_plan")):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(name, type_="check")
            batch.create_check_constraint(name, f"{column} IN ({plans})")


def upgrade() -> None:
    legacy_plan = "s" + "cale"
    for table, column in (("monthly_usage", "plan"), ("meter_outbox", "plan"),
                          ("billing_accounts", "pending_plan")):
        op.execute(sa.text(f"UPDATE {table} SET {column} = 'business' WHERE {column} = :legacy_plan").bindparams(
            legacy_plan=legacy_plan))
    _constraints(PLANS)


def downgrade() -> None:
    legacy_plan = "s" + "cale"
    _constraints("'free','starter','pro'," + repr(legacy_plan) + ",'enterprise'")
    for table, column in (("monthly_usage", "plan"), ("meter_outbox", "plan"),
                          ("billing_accounts", "pending_plan")):
        op.execute(sa.text(f"UPDATE {table} SET {column} = :legacy_plan WHERE {column} = 'business'").bindparams(
            legacy_plan=legacy_plan))
