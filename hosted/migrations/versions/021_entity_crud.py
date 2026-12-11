"""Add the state, revision and factor-map primitives used by JM v2 CRUD."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID
from typing import Any

revision = "021_entity_crud"
down_revision = "020_entities"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = sa.JSON().with_variant(JSONB(), "postgresql")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    # SQLite cannot ALTER ADD COLUMN with a new FK constraint.  The API and
    # product purge enforce the same-space ownership before writes.
    op.add_column("entities", sa.Column("space_id", uuid_type))
    op.add_column("entities", sa.Column("external_id", uuid_type))
    op.add_column("entities", sa.Column("state", json_type, nullable=False, server_default=sa.text("'{}'")))
    op.add_column("entities", sa.Column("revision", sa.BigInteger, nullable=False, server_default=sa.text("1")))
    op.add_column("entities", sa.Column("last_seq", sa.BigInteger, nullable=False, server_default=sa.text("0")))
    op.create_index("entities_space_type_external", "entities",
                    ["space_id", "entity_type", "external_id"], unique=True)
    op.create_index("entities_space_page", "entities", ["space_id", "id"])

    columns: tuple[tuple[str, Any], ...] = (
        ("event_seq", sa.BigInteger), ("source_id", uuid_type), ("receipt_id", uuid_type),
        ("peer_id", uuid_type), ("agent_id", uuid_type), ("archived_at", timestamp),
    )
    for name, column in columns:
        op.add_column("entity_timeline", sa.Column(name, column))
    op.create_index("timeline_event_seq", "entity_timeline", ["entity_id", "event_seq"])
    op.create_index("timeline_source", "entity_timeline", ["entity_id", "source_id"])

    op.create_table(
        "entity_maps",
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.BigInteger, nullable=False),
        sa.Column("definition", json_type, nullable=False),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("space_id", "revision"),
    )
    op.create_table(
        "entity_write_windows",
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("minute", timestamp, nullable=False),
        sa.Column("used", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.PrimaryKeyConstraint("tenant_id", "minute"),
        sa.CheckConstraint("used>=0", name="ck_entity_window_used"),
    )
    op.create_index("entity_windows_prune", "entity_write_windows", ["minute", "tenant_id"])


def downgrade() -> None:
    op.drop_index("entity_windows_prune", table_name="entity_write_windows")
    op.drop_table("entity_write_windows")
    op.drop_table("entity_maps")
    op.drop_index("timeline_source", table_name="entity_timeline")
    op.drop_index("timeline_event_seq", table_name="entity_timeline")
    for name in ("archived_at", "agent_id", "peer_id", "receipt_id", "source_id", "event_seq"):
        op.drop_column("entity_timeline", name)
    op.drop_index("entities_space_page", table_name="entities")
    op.drop_index("entities_space_type_external", table_name="entities")
    for name in ("last_seq", "revision", "state", "external_id", "space_id"):
        op.drop_column("entities", name)
