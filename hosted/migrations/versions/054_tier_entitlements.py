"""Extend billing plans and preserve scan usage after space deletion."""
import sqlalchemy as sa
from alembic import op

revision = "054_tier_entitlements"
down_revision = "052_entity_memory"
branch_labels = None
depends_on = None


def _constraints(plans: str) -> None:
    for table, column, name in (("monthly_usage", "plan", "ck_usage_plan"),
                                ("meter_outbox", "plan", "ck_meter_plan"),
                                ("billing_accounts", "pending_plan", "ck_pending_plan")):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(name, type_="check")
            batch.create_check_constraint(name, f"{column} IN ({plans})")


def upgrade() -> None:
    _constraints("'free','starter','pro','business','enterprise'")
    op.create_index("decisions_memory_subject", "decisions", ["space_id", "entity_memory_id"],
                    sqlite_where=sa.text("entity_memory_id IS NOT NULL"),
                    postgresql_where=sa.text("entity_memory_id IS NOT NULL"))
    op.add_column("monthly_usage", sa.Column("scans", sa.BigInteger(), nullable=False, server_default="0"))
    # Seed this month's retained scan attempts. Historical adapter budgets count
    # calls (sometimes two per scan), so they cannot substitute for scan counts.
    from datetime import datetime, timezone
    month = datetime.now(timezone.utc).date().replace(day=1)
    op.get_bind().execute(sa.text("""
        INSERT INTO monthly_usage (tenant_id, month, plan, unit_usd, scored, verified, scans)
        SELECT s.tenant_id, :month, COALESCE((
            SELECT u.plan FROM monthly_usage u
            WHERE u.tenant_id = s.tenant_id AND u.month <= :month
            ORDER BY u.month DESC LIMIT 1
        ), 'free'), 0, 0, 0, COUNT(*)
        FROM expertise_scans s WHERE s.day >= :month GROUP BY s.tenant_id
        ON CONFLICT (tenant_id, month) DO UPDATE SET scans = excluded.scans
    """).bindparams(sa.bindparam("month", month, type_=sa.Date())))


def downgrade() -> None:
    _constraints("'free','pro','business'")
    op.drop_column("monthly_usage", "scans")
    op.drop_index("decisions_memory_subject", table_name="decisions")
