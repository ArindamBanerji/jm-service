"""Persist immutable entity issuance snapshots for JM v2 scoring."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "022_entity_scoring"
down_revision = "021_entity_crud"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("decisions", sa.Column("entity_snapshot", json_type))
    op.add_column("decisions", sa.Column("entity_map_revision", sa.BigInteger))
    op.create_index("decisions_entity_snapshot", "decisions", ["tenant_id", "entity_id", "receipt_id"])


def downgrade() -> None:
    op.drop_index("decisions_entity_snapshot", table_name="decisions")
    op.drop_column("decisions", "entity_map_revision")
    op.drop_column("decisions", "entity_snapshot")
