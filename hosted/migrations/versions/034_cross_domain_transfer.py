"""Add durable cross-domain transfer history and ledger provenance."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "034_cross_domain_transfer"
down_revision = "033_judgment_capital_graduation"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = JSONB().with_variant(sa.JSON(), "sqlite")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.batch_alter_table("graduation_ledger") as batch:
        batch.drop_constraint("ck_graduation_trigger", type_="check")
        batch.drop_constraint("ck_graduation_transition", type_="check")
        batch.create_check_constraint(
            "ck_graduation_trigger",
            "trigger IN ('threshold_met','regime_shift','admin_override','requalification_passed','evidence_insufficient','transfer_applied')",
        )
        batch.create_check_constraint(
            "ck_graduation_transition",
            "(previous_level <> new_level) OR trigger = 'transfer_applied'",
        )
    op.create_table(
        "transfer_history",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recipient_space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("donor_space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", timestamp, nullable=False),
        sa.Column("decisions_at_transfer", sa.Integer, nullable=False),
        sa.Column("donor_verified_count", sa.Integer, nullable=False),
        sa.Column("donor_accuracy", sa.Float, nullable=False),
        sa.Column("donor_gate_status", json_type, nullable=False),
        sa.Column("mapping", json_type, nullable=False),
        sa.Column("package", json_type, nullable=False),
        sa.Column("pre_state", json_type, nullable=False),
        sa.Column("reverted_at", timestamp),
    )
    op.create_index("transfer_history_recipient_page", "transfer_history",
                    ["tenant_id", "recipient_space_id", "created_at", "id"])


def downgrade() -> None:
    bind = op.get_bind()
    for name in ('transfer_history',):
        if bind.scalar(sa.select(sa.literal(1)).select_from(sa.table(name)).limit(1)):
            raise RuntimeError(f"Archive and drain {name} before downgrade")
    ledger = sa.table("graduation_ledger", sa.column("trigger"))
    if bind.scalar(sa.select(sa.literal(1)).select_from(ledger).where(ledger.c.trigger == "transfer_applied").limit(1)):
        raise RuntimeError("Archive transfer graduation records before downgrade")
    op.drop_index("transfer_history_recipient_page", table_name="transfer_history")
    op.drop_table("transfer_history")
    with op.batch_alter_table("graduation_ledger") as batch:
        batch.drop_constraint("ck_graduation_trigger", type_="check")
        batch.drop_constraint("ck_graduation_transition", type_="check")
        batch.create_check_constraint(
            "ck_graduation_trigger",
            "trigger IN ('threshold_met','regime_shift','admin_override','requalification_passed','evidence_insufficient')",
        )
        batch.create_check_constraint("ck_graduation_transition", "previous_level <> new_level")
