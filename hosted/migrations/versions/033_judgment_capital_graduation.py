"""Add append-only graduation history and judgment-capital assumptions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "033_judgment_capital_graduation"
down_revision = "032_regime"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = JSONB().with_variant(sa.JSON(), "sqlite")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "graduation_ledger",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category_id", sa.String(128), nullable=False),
        sa.Column("previous_level", sa.String(16), nullable=False),
        sa.Column("new_level", sa.String(16), nullable=False),
        sa.Column("timestamp", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("evidence_json", json_type, nullable=False),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column("receipt_id", uuid_type, sa.ForeignKey("decisions.receipt_id", ondelete="SET NULL")),
        sa.CheckConstraint("previous_level IN ('SHADOW','PROPOSE','ACT')", name="ck_graduation_previous_level"),
        sa.CheckConstraint("new_level IN ('SHADOW','PROPOSE','ACT')", name="ck_graduation_new_level"),
        sa.CheckConstraint("trigger IN ('threshold_met','regime_shift','admin_override','requalification_passed','evidence_insufficient')",
                           name="ck_graduation_trigger"),
        sa.CheckConstraint("previous_level <> new_level", name="ck_graduation_transition"),
    )
    op.create_index("graduation_scope_page", "graduation_ledger",
                    ["tenant_id", "space_id", "timestamp", "id"])
    op.create_index("graduation_category_page", "graduation_ledger",
                    ["tenant_id", "space_id", "category_id", "timestamp", "id"])
    op.create_table(
        "judgment_capital_configs",
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cost_per_error", json_type, nullable=False),
        sa.Column("replacement_cost_per_decision", sa.Float, nullable=False, server_default=sa.text("50")),
        sa.Column("accuracy_without_learning", sa.Float, nullable=False, server_default=sa.text("0.55")),
        sa.Column("decisions_per_year", sa.Integer, nullable=False, server_default=sa.text("2000")),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("replacement_cost_per_decision >= 0", name="ck_capital_replacement_cost"),
        sa.CheckConstraint("accuracy_without_learning >= 0 AND accuracy_without_learning <= 1", name="ck_capital_baseline"),
        sa.CheckConstraint("decisions_per_year >= 0", name="ck_capital_decisions_year"),
    )
    op.create_index("capital_config_tenant", "judgment_capital_configs", ["tenant_id", "space_id"])


def downgrade() -> None:
    bind = op.get_bind()
    for name in ('graduation_ledger', 'judgment_capital_configs'):
        if bind.scalar(sa.select(sa.literal(1)).select_from(sa.table(name)).limit(1)):
            raise RuntimeError(f"Archive and drain {name} before downgrade")
    op.drop_index("capital_config_tenant", table_name="judgment_capital_configs")
    op.drop_table("judgment_capital_configs")
    op.drop_index("graduation_category_page", table_name="graduation_ledger")
    op.drop_index("graduation_scope_page", table_name="graduation_ledger")
    op.drop_table("graduation_ledger")
