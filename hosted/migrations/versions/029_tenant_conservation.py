"""Add tenant policy and authorization accounting after agent registration."""

from datetime import datetime, timedelta, timezone
from alembic import op
import sqlalchemy as sa
from jm_hosted.conservation.schema import metadata, days, space_days, policy
from jm_hosted.db.models import decisions, tenants

revision = "029_tenant_conservation"
down_revision = "028_agent_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    metadata.create_all(bind, checkfirst=False)
    op.add_column("decisions", sa.Column("tenant_policy_revision", sa.BigInteger))
    op.add_column("decisions", sa.Column("authorization_tier", sa.String(8)))
    op.add_column("decisions", sa.Column("local_candidate_tier", sa.String(8)))
    op.add_column("decisions", sa.Column("budget_day", sa.Date))
    op.create_index(
        "tenant_conservation_evidence",
        "decisions",
        ["tenant_id", "space_id", "epoch", "category", "scored_at", "receipt_id"],
    )
    # Prior erasures may have removed same-day receipts. Only a full UTC day is authoritative.
    first_day = datetime.now(timezone.utc).date() + timedelta(days=1)
    bind.execute(
        sa.insert(policy).from_select(
            ["tenant_id", "first_complete_day"],
            sa.select(tenants.c.id, sa.literal(first_day, type_=sa.Date)),
        )
    )
    # Reconcile surviving legacy receipts, including earlier authorizations on cutover day.
    day: sa.ColumnElement
    if bind.dialect.name == "postgresql":
        day = sa.cast(sa.func.timezone("UTC", decisions.c.scored_at), sa.Date)
    else:
        day = sa.type_coerce(sa.func.date(decisions.c.scored_at), sa.Date)
    act = sa.case((decisions.c.score_response["tier"].as_string() == "ACT", 1), else_=0)
    for table, groups in [
        (space_days, [decisions.c.tenant_id, day, decisions.c.space_id]),
        (days, [decisions.c.tenant_id, day]),
    ]:
        cols = ["tenant_id", "utc_day"] + (["space_id"] if table is space_days else [])
        bind.execute(
            sa.insert(table).from_select(
                cols + ["issued", "act_authorized"],
                sa.select(*groups, sa.func.count(), sa.func.sum(act)).group_by(*groups),
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.scalar(
        sa.select(sa.literal(1)).select_from(policy).where(policy.c.enabled).limit(1)
    ):
        raise RuntimeError("Disable tenant conservation before downgrade")
    op.drop_index("tenant_conservation_evidence", table_name="decisions")
    for name in (
        "budget_day",
        "local_candidate_tier",
        "authorization_tier",
        "tenant_policy_revision",
    ):
        op.drop_column("decisions", name)
    metadata.drop_all(bind, checkfirst=False)
