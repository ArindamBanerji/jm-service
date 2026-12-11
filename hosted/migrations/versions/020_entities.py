"""Add tenant-scoped entities and their timeline, links and configuration."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "020_entities"
down_revision = "019_hosted_operations"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = sa.JSON().with_variant(JSONB(), "postgresql")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "entities",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(256), nullable=False),
        sa.Column("external_key", sa.String(256)),
        sa.Column("metadata", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "entity_type", "external_key", name="uq_entity_tenant_type_key"),
        sa.CheckConstraint(
            "entity_type IN ('person','project','initiative','system','customer')",
            name="ck_entity_type",
        ),
    )
    op.create_index("entities_tenant_page", "entities", ["tenant_id", "id"])
    op.create_index("entities_tenant_type_page", "entities", ["tenant_id", "entity_type", "id"])

    op.create_table(
        "entity_timeline",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("entity_id", uuid_type, sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("event_data", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "event_type IN ('created','updated','scored','verified','linked','unlinked')",
            name="ck_entity_timeline_event_type",
        ),
    )
    op.create_index(
        "entity_timeline_recent", "entity_timeline",
        ["entity_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )

    op.create_table(
        "entity_links",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_entity_id", uuid_type, sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_entity_id", uuid_type, sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("link_type", sa.String(64), nullable=False),
        sa.Column("confidence", sa.Float),
        sa.Column("metadata", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "source_entity_id", "target_entity_id", "link_type",
                           name="uq_entity_link"),
        sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
                           name="ck_entity_link_confidence"),
        sa.CheckConstraint("source_entity_id <> target_entity_id", name="ck_entity_link_distinct"),
    )
    op.create_index("entity_links_source_page", "entity_links", ["source_entity_id", "id"])
    op.create_index("entity_links_target_page", "entity_links", ["target_entity_id", "id"])
    op.create_index("entity_links_tenant_page", "entity_links", ["tenant_id", "id"])

    op.create_table(
        "entity_config",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("entity_id", uuid_type, sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("factor_map", json_type, nullable=False),
        sa.Column("extractor_version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("entity_id", "space_id", name="uq_entity_config"),
    )
    op.create_index("entity_config_space_page", "entity_config", ["space_id", "entity_id"])
    # SQLite cannot ALTER TABLE ADD COLUMN with a new foreign-key constraint.
    # The router enforces the tenant/entity relationship before inserting.
    op.add_column("decisions", sa.Column("entity_id", uuid_type))
    op.create_index("decisions_entity", "decisions", ["entity_id", "receipt_id"])


def downgrade() -> None:
    op.drop_index("decisions_entity", table_name="decisions")
    op.drop_column("decisions", "entity_id")
    op.drop_index("entity_config_space_page", table_name="entity_config")
    op.drop_table("entity_config")
    op.drop_index("entity_links_tenant_page", table_name="entity_links")
    op.drop_index("entity_links_target_page", table_name="entity_links")
    op.drop_index("entity_links_source_page", table_name="entity_links")
    op.drop_table("entity_links")
    op.drop_index("entity_timeline_recent", table_name="entity_timeline")
    op.drop_table("entity_timeline")
    op.drop_index("entities_tenant_type_page", table_name="entities")
    op.drop_index("entities_tenant_page", table_name="entities")
    op.drop_table("entities")
