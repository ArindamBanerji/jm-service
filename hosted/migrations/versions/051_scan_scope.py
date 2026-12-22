"""Bind queued children to their job scope and preserve short-lived plugin replay identity."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "051_scan_scope"
down_revision = "050_scan_envelopes"
branch_labels = None
depends_on = None

CHILDREN = (
    ("brain_sources", "id", "fk_brain_source_job_scope"),
    ("brain_scan_keys", "scan_id", "fk_brain_key_job_scope"),
)


def upgrade() -> None:
    op.add_column("expertise_scans", sa.Column("replay_binding", JSONB().with_variant(sa.JSON(), "sqlite")))
    op.create_index("uq_brain_job_scope", "brain_jobs", ["tenant_id", "space_id", "id"], unique=True)
    for table, key, constraint in CHILDREN:
        with op.batch_alter_table(table) as batch:
            batch.create_foreign_key(constraint, "brain_jobs", ["tenant_id", "space_id", key],
                                     ["tenant_id", "space_id", "id"], ondelete="CASCADE")


def downgrade() -> None:
    for table, _, constraint in reversed(CHILDREN):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(constraint, type_="foreignkey")
    op.drop_index("uq_brain_job_scope", table_name="brain_jobs")
    op.drop_column("expertise_scans", "replay_binding")
