"""Versioned evaluation agent directory."""
from alembic import op
from jm_hosted.db.models import eval_agents

revision = "060_eval_agents"
down_revision = "059_five_tier_pricing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    eval_agents.create(op.get_bind())


def downgrade() -> None:
    eval_agents.drop(op.get_bind())
