"""Keep recent verified qualities and expert reset audits with their entity."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "053_entity_windows"
down_revision = "052_entity_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("qualities", "resets"):
        op.add_column("entity_memory", sa.Column(name, JSONB().with_variant(sa.JSON(), "sqlite"),
                      nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column("entity_memory", "resets")
    op.drop_column("entity_memory", "qualities")
