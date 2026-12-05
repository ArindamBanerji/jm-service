"""Reserve the optional hosted JM namespace before creating tables."""
from alembic import op

from jm_hosted.storage.schema import jm_schema

revision = "000_jm_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    if jm_schema(op.get_bind().dialect.name):
        op.execute("CREATE SCHEMA IF NOT EXISTS jm")


def downgrade() -> None:
    # The Alembic version table lives in jm, so leave its schema in place.
    pass
