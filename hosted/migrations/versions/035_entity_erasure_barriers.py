"""Provision subject-erasure barriers before request-time fence checks."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "035_entity_erasure_barriers"
down_revision = "034_cross_domain_transfer"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
timestamp = sa.DateTime(timezone=True)


def _table_exists(bind: sa.Connection) -> bool:
    return "entity_erasure_barriers" in sa.inspect(bind).get_table_names()


def upgrade() -> None:
    bind = op.get_bind()
    if not _table_exists(bind):
        op.create_table(
            "entity_erasure_barriers",
            sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"),
                      primary_key=True, nullable=False),
            sa.Column("entity_id", uuid_type, nullable=True),
            sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        )
    else:
        columns = {column["name"] for column in sa.inspect(bind).get_columns("entity_erasure_barriers")}
        if "created_at" not in columns:
            op.add_column(
                "entity_erasure_barriers",
                sa.Column("created_at", timestamp, nullable=True, server_default=sa.func.now()),
            )
    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("entity_erasure_barriers")}
    if "entity_erasure_barriers_space_idx" not in indexes:
        op.create_index("entity_erasure_barriers_space_idx", "entity_erasure_barriers", ["space_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if not _table_exists(bind):
        return
    if bind.execute(sa.text("SELECT 1 FROM entity_erasure_barriers LIMIT 1")).first() is not None:
        raise RuntimeError("Archive entity erasure barriers before downgrade")
    op.drop_index("entity_erasure_barriers_space_idx", table_name="entity_erasure_barriers")
    op.drop_table("entity_erasure_barriers")
