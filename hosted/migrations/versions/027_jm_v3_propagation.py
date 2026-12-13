"""Add dormant propagation rule, chain and contribution tables."""

from alembic import op
import sqlalchemy as sa
from jm_hosted.propagation.schema_027 import rules, work, effects, cells

revision = "027_jm_v3_propagation"
down_revision = "026_entity_dependencies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in (rules, work, effects, cells):
        table.create(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    for table in (rules, work, effects, cells):
        if bind.execute(sa.select(sa.literal(1)).select_from(table).limit(1)).first():
            raise RuntimeError("Drain propagation data before downgrade")
    for table in (cells, effects, work, rules):
        table.drop(bind)
