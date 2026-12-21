"""Optional space policy, immutable receipt attribution and entity graduation."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "044_expertise_policy"
down_revision = "043_scorer_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "spaces",
        sa.Column("expertise_policy", sa.JSON().with_variant(JSONB(), "postgresql")),
    )
    op.add_column("decisions", sa.Column("expertise_source", sa.String(36)))
    op.add_column(
        "entities",
        sa.Column(
            "expertise_graduated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_index(
        "decisions_expertise_subject",
        "decisions",
        ["tenant_id", "space_id", "entity_id"],
    )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT 1 FROM entities WHERE expertise_graduated LIMIT 1")
    ):
        raise RuntimeError("Downgrade would forget permanent expertise graduations")
    op.drop_index("decisions_expertise_subject", table_name="decisions")
    op.drop_column("entities", "expertise_graduated")
    op.drop_column("decisions", "expertise_source")
    op.drop_column("spaces", "expertise_policy")
