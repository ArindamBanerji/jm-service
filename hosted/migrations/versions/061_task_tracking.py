"""Group issued decisions into space-scoped tasks."""
from alembic import op
from jm_hosted.db.models import tasks

revision = "061_task_tracking"
down_revision = "060_eval_agents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tasks.create(bind)
    datatype = "VARCHAR(36)" if bind.dialect.name == "sqlite" else "UUID"
    # An inline nullable FK preserves SQLite's existing decision triggers and rows.
    op.execute(f"ALTER TABLE decisions ADD COLUMN task_id {datatype} REFERENCES tasks(id)")
    op.create_index("ix_decisions_task_id", "decisions", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_decisions_task_id", table_name="decisions")
    op.drop_column("decisions", "task_id")
    tasks.drop(op.get_bind())
