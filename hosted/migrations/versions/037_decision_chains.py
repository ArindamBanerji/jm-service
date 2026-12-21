"""Receipt-scoped decision chaining and retained propagation history."""
from alembic import op
from sqlalchemy import (CheckConstraint, Column, DateTime, ForeignKey, Index, JSON,
                        MetaData, String, Table, Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "037_decision_chains"
down_revision = "036_brain_records"
branch_labels = None
depends_on = None

metadata = MetaData()
uuid_type = UUID(as_uuid=False).with_variant(String(36), "sqlite")
json_type = JSONB().with_variant(JSON(), "sqlite")
timestamp = DateTime(timezone=True)
Table("spaces", metadata, Column("id", uuid_type, primary_key=True))
decision_chains = Table("decision_chains", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", Text, nullable=False),
    Column("source_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("target_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("factor_mapping", json_type, nullable=False),
    Column("propagation_mode", Text, nullable=False, server_default="on_verify"),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("source_space_id", "target_space_id", "tenant_id", name="uq_chain_pair"),
    CheckConstraint("source_space_id <> target_space_id", name="ck_chain_distinct"),
    CheckConstraint("propagation_mode = 'on_verify'", name="ck_chain_mode"))
Index("ix_chain_target", decision_chains.c.target_space_id)
chain_propagation_log = Table("chain_propagation_log", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", Text, nullable=False),
    # Keep the immutable chain identity and scope after the live FK is cleared.
    Column("original_chain_id", uuid_type, nullable=False),
    Column("chain_id", uuid_type, ForeignKey("decision_chains.id", ondelete="SET NULL")),
    Column("source_space_id", uuid_type, nullable=False),
    Column("target_space_id", uuid_type, nullable=False),
    Column("source_receipt_id", uuid_type, nullable=False),
    Column("factors_written", json_type, nullable=False),
    Column("status", Text, nullable=False),
    Column("error_detail", Text),
    Column("propagated_at", timestamp, nullable=False),
    CheckConstraint("status IN ('success','failed')", name="ck_chain_result"),
    UniqueConstraint("original_chain_id", "source_receipt_id", name="uq_chain_receipt"))
Index("ix_chain_history", chain_propagation_log.c.tenant_id, chain_propagation_log.c.source_space_id,
      chain_propagation_log.c.propagated_at)

def upgrade() -> None:
    for table in (decision_chains, chain_propagation_log):
        table.create(op.get_bind())


def downgrade() -> None:
    op.drop_table("chain_propagation_log")
    op.drop_table("decision_chains")
