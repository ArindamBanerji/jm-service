"""C6 plan names across usage, pending changes and metering snapshots.

Recorded prices and quantities are preserved. Downgrade uses volume as the
canonical legacy name for business; the three former business variants cannot be
recovered after consolidation.
"""
from alembic import op
import sqlalchemy as sa

revision = "011_c6_plans"
down_revision = "010_self_serve_auth"
branch_labels = None
depends_on = None

NEW_PLANS = "'free','pro','business'"
OLD_PLANS = "'explorer','builder','volume','volume_full','enterprise'"
PLAN_COLUMNS = (("monthly_usage", "plan"), ("billing_accounts", "pending_plan"),
                ("meter_outbox", "plan"))


def _rename(mapping: dict[str, str]) -> None:
    for name, column in PLAN_COLUMNS:
        table = sa.table(name, sa.column(column, sa.Text()))
        value = table.c[column]
        op.execute(table.update().where(value.in_(list(mapping))).values(
            {column: sa.case(mapping, value=value, else_=value)}))


def upgrade() -> None:
    # Remove the old check before changing any persisted values.
    with op.batch_alter_table("monthly_usage") as batch:
        batch.drop_constraint("ck_usage_plan", type_="check")
    _rename({"explorer": "free", "builder": "pro", "volume": "business",
             "volume_full": "business", "enterprise": "business"})
    with op.batch_alter_table("monthly_usage") as batch:
        batch.alter_column("plan", existing_type=sa.Text(), existing_nullable=False,
                           server_default=sa.text("'free'"))
        batch.create_check_constraint("ck_usage_plan", f"plan IN ({NEW_PLANS})")
    with op.batch_alter_table("billing_accounts") as batch:
        batch.create_check_constraint("ck_pending_plan", f"pending_plan IN ({NEW_PLANS})")
    with op.batch_alter_table("meter_outbox") as batch:
        batch.create_check_constraint("ck_meter_plan", f"plan IN ({NEW_PLANS})")


def downgrade() -> None:
    # Drop every C6 check before restoring legacy values. Revision 010 had no
    # pending-plan or meter-plan checks; only the usage check is reinstated.
    for table, constraint in (("monthly_usage", "ck_usage_plan"),
                              ("billing_accounts", "ck_pending_plan"),
                              ("meter_outbox", "ck_meter_plan")):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(constraint, type_="check")
    _rename({"free": "explorer", "pro": "builder", "business": "volume"})
    with op.batch_alter_table("monthly_usage") as batch:
        batch.alter_column("plan", existing_type=sa.Text(), existing_nullable=False,
                           server_default=None)
        batch.create_check_constraint("ck_usage_plan", f"plan IN ({OLD_PLANS})")
