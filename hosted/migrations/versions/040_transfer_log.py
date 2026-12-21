"""Index outgoing transfers, including snapshots taken before the dashboard."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "040_transfer_log"
down_revision = "039_cohort_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uid = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
    js = JSONB().with_variant(sa.JSON(), "sqlite")
    stamp = sa.DateTime(timezone=True)
    op.add_column("spaces", sa.Column("first_gate_open_decisions", sa.BigInteger))
    log = op.create_table("transfer_log",
        sa.Column("id", uid, primary_key=True),
        sa.Column("source_space_id", uid, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_space_id", uid, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transferred_at", stamp, nullable=False),
        sa.Column("centroid_count", sa.Integer, nullable=False),
        sa.Column("category_count", sa.Integer, nullable=False),
        sa.Column("factor_coverage", js, nullable=False),
        sa.Column("tenant_id", sa.Text, nullable=False))
    op.create_index("ix_transfer_log_source", "transfer_log", ["tenant_id", "source_space_id", "transferred_at", "id"])
    # Revision 034 already captured immutable, recipient-ordered packages.
    history = sa.table("transfer_history", sa.column("id", uid), sa.column("tenant_id", uid),
        sa.column("donor_space_id", uid), sa.column("recipient_space_id", uid), sa.column("created_at", stamp),
        sa.column("package", js))
    bind = op.get_bind()
    for batch in bind.execute(sa.select(history)).mappings().partitions(100):
        rows = []
        for row in batch:
            package = row["package"]
            categories, actions, _ = package["shape"]
            count = categories * actions
            rows.append(dict(id=row["id"], tenant_id=str(row["tenant_id"]), source_space_id=row["donor_space_id"],
                target_space_id=row["recipient_space_id"], transferred_at=row["created_at"], centroid_count=count,
                category_count=categories, factor_coverage=dict.fromkeys(package["factors"], count)))
        bind.execute(log.insert(), rows)


def downgrade() -> None:
    # The source packages remain in the existing transfer history for a later upgrade.
    op.drop_table("transfer_log")
    op.drop_column("spaces", "first_gate_open_decisions")
