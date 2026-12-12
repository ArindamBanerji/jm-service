"""Persist optional agent attribution on scored decisions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "023_agent_attribution"
down_revision = "022_entity_scoring"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")


def upgrade() -> None:
    op.add_column("decisions", sa.Column("agent_id", uuid_type))


def downgrade() -> None:
    op.drop_column("decisions", "agent_id")
