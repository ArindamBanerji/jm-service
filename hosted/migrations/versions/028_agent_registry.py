"""Register v3 agents, credentials and independent learning partitions.

The V3-01 lane owns revision 027 at the serial join. This branch is tested
from the V2-10 head with the joined 027 revision present.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "028_agent_registry"
down_revision = "027_jm_v3_propagation"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = sa.JSON().with_variant(sa.JSON(), "postgresql")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("decisions", sa.Column("partition_agent_id", uuid_type, nullable=True))
    op.create_index("decisions_partition", "decisions",
                    ["space_id", "partition_agent_id", "category", "scored_at", "receipt_id"])
    op.create_table(
        "agent_registry",
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", uuid_type, nullable=False),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(512), nullable=False, server_default=sa.text("''")),
        sa.Column("allowed_entity_types", json_type, nullable=False),
        sa.Column("allowed_categories", json_type, nullable=False),
        sa.Column("read_fields", json_type, nullable=False),
        sa.Column("gate_overrides", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("revision", sa.BigInteger, nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("retired_at", timestamp),
        sa.PrimaryKeyConstraint("space_id", "agent_id"),
        sa.CheckConstraint("status IN ('active','suspended','retired')", name="ck_agent_status"),
        sa.CheckConstraint("revision > 0", name="ck_agent_revision"),
    )
    op.create_index("uq_agent_active_name", "agent_registry", ["space_id", "name"],
                    unique=True, postgresql_where=sa.text("status <> 'retired'"),
                    sqlite_where=sa.text("status <> 'retired'"))
    op.create_index("agent_registry_tenant_page", "agent_registry",
                    ["tenant_id", "space_id", "agent_id"])
    op.create_table(
        "agent_credentials",
        sa.Column("space_id", uuid_type, nullable=False),
        sa.Column("agent_id", uuid_type, nullable=False),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key_id", uuid_type, sa.ForeignKey("api_keys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default=sa.text("'scorer'")),
        sa.Column("can_verify", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("retired_at", timestamp),
        sa.PrimaryKeyConstraint("space_id", "agent_id", "key_id"),
        sa.ForeignKeyConstraint(["space_id", "agent_id"],
                                ["agent_registry.space_id", "agent_registry.agent_id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("space_id", "key_id", name="uq_agent_credential_key"),
        sa.CheckConstraint("role IN ('scorer','verifier','writer')", name="ck_agent_credential_role"),
    )
    op.create_index("agent_credentials_key", "agent_credentials",
                    ["tenant_id", "key_id", "active"])
    op.create_table(
        "agent_partitions",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("space_id", uuid_type, nullable=False),
        sa.Column("agent_id", uuid_type, nullable=False),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("epoch", sa.Integer, nullable=False),
        sa.Column("map_revision", sa.BigInteger, nullable=False),
        sa.Column("prior_identity", sa.String(64), nullable=False),
        sa.Column("cold_checkpoint", json_type, nullable=False),
        sa.Column("live_checkpoint", json_type, nullable=False),
        sa.Column("checkpoint_mac", sa.String(64), nullable=False),
        sa.Column("scorer_revision", sa.BigInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("issued_count", sa.BigInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("verified_count", sa.BigInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("revision", sa.BigInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["space_id", "agent_id"],
                                ["agent_registry.space_id", "agent_registry.agent_id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["space_id", "epoch"],
                                ["entity_epochs.space_id", "entity_epochs.epoch"]),
        sa.ForeignKeyConstraint(["space_id", "map_revision"],
                                ["entity_maps.space_id", "entity_maps.revision"]),
        sa.UniqueConstraint("space_id", "agent_id", "epoch", "map_revision",
                            name="uq_agent_partition_revision"),
        sa.CheckConstraint("epoch >= 0 AND map_revision >= 0", name="ck_agent_partition_scope"),
        sa.CheckConstraint("issued_count >= 0 AND verified_count >= 0", name="ck_agent_partition_counts"),
    )
    op.create_index("agent_partitions_scope", "agent_partitions",
                    ["tenant_id", "space_id", "agent_id", "epoch", "map_revision"])


def downgrade() -> None:
    connection = op.get_bind()
    if connection.execute(sa.text(
        "SELECT 1 FROM agent_partitions WHERE issued_count > 0 OR verified_count > 0 LIMIT 1"
    )).first():
        raise RuntimeError("Agent partition history must be erased before downgrading")
    if connection.execute(sa.text(
        "SELECT 1 FROM decisions WHERE partition_agent_id IS NOT NULL LIMIT 1"
    )).first():
        raise RuntimeError("Partition-attributed receipts require erasure before downgrading")
    op.drop_index("agent_partitions_scope", table_name="agent_partitions")
    op.drop_table("agent_partitions")
    op.drop_index("agent_credentials_key", table_name="agent_credentials")
    op.drop_table("agent_credentials")
    op.drop_index("agent_registry_tenant_page", table_name="agent_registry")
    op.drop_index("uq_agent_active_name", table_name="agent_registry")
    op.drop_table("agent_registry")
    op.drop_index("decisions_partition", table_name="decisions")
    op.drop_column("decisions", "partition_agent_id")
