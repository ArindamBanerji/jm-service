"""Add durable entity Dream rules, schedules, runs, items and tenant leases."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "025_entity_dream"
down_revision = "024_entity_epochs"
branch_labels = None
depends_on = None

uuid_type = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
json_type = sa.JSON().with_variant(JSONB(), "postgresql")
timestamp = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "entity_dream_rules",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_version", sa.Integer, nullable=False), sa.Column("name", sa.Text, nullable=False),
        sa.Column("rule_type", sa.Text, nullable=False), sa.Column("definition", json_type, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default=sa.text("'active'")),
        sa.Column("created_by", sa.Text, nullable=False, server_default=sa.text("'owner'")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("space_id", "name", "rule_version", name="uq_dream_rule_version"),
        sa.CheckConstraint("rule_type IN ('stale_field_decay','recompute')", name="ck_dream_rule_type"),
        sa.CheckConstraint("status IN ('active','disabled')", name="ck_dream_rule_status"),
        sa.CheckConstraint("rule_version>0", name="ck_dream_rule_version_positive"),
    )
    op.create_index("dream_rules_space_status", "entity_dream_rules", ["space_id", "status", "name", "rule_version"])
    op.create_table(
        "entity_dream_schedules",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_id", uuid_type, sa.ForeignKey("entity_dream_rules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("interval_seconds", sa.Integer, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("next_run_at", timestamp), sa.Column("last_scheduled_for", timestamp),
        sa.Column("revision", sa.BigInteger, nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("space_id", "rule_id", name="uq_dream_schedule_rule"),
        sa.CheckConstraint("interval_seconds>=60 AND interval_seconds<=604800", name="ck_dream_schedule_interval"),
        sa.CheckConstraint("revision>0", name="ck_dream_schedule_revision"),
    )
    op.create_index("dream_schedule_due", "entity_dream_schedules", ["enabled", "next_run_at", "id"])
    op.create_table(
        "entity_dream_runs",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_id", uuid_type, sa.ForeignKey("entity_dream_rules.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_version", sa.Integer, nullable=False), sa.Column("epoch", sa.Integer, nullable=False),
        sa.Column("trigger", sa.Text, nullable=False), sa.Column("scheduled_for", timestamp),
        sa.Column("status", sa.Text, nullable=False, server_default=sa.text("'queued'")),
        sa.Column("next_due_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("cursor_entity_id", uuid_type), sa.Column("lease_until", timestamp),
        sa.Column("lease_token", sa.Text), sa.Column("worker_id", sa.Text),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text), sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()), sa.Column("completed_at", timestamp),
        sa.UniqueConstraint("space_id", "id", name="uq_dream_run_space_id"),
        sa.CheckConstraint("trigger IN ('manual','scheduled','catchup')", name="ck_dream_run_trigger"),
        sa.CheckConstraint("status IN ('queued','running','completed','failed','cancelled','skipped')", name="ck_dream_run_status"),
        sa.CheckConstraint("attempts>=0", name="ck_dream_run_attempts"),
    )
    op.create_index("dream_runs_due", "entity_dream_runs", ["status", "next_due_at", "tenant_id", "id"])
    active = sa.text("status IN ('queued', 'running')")
    op.create_index("dream_runs_active_unique", "entity_dream_runs", ["space_id", "epoch", "rule_version"], unique=True,
                    postgresql_where=active, sqlite_where=active)
    op.create_table(
        "entity_dream_items",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("space_id", uuid_type, sa.ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id", uuid_type, sa.ForeignKey("entity_dream_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", uuid_type, sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_version", sa.Integer, nullable=False),
        sa.Column("state", sa.Text, nullable=False, server_default=sa.text("'queued'")),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("lease_until", timestamp), sa.Column("lease_token", sa.Text),
        sa.Column("source_revision", sa.BigInteger), sa.Column("source_watermark", timestamp),
        sa.Column("result", json_type), sa.Column("error_code", sa.Text),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("run_id", "entity_id", "rule_version", name="uq_dream_item_identity"),
        sa.CheckConstraint("state IN ('queued','running','completed','failed','cancelled','skipped')", name="ck_dream_item_state"),
        sa.CheckConstraint("attempts>=0", name="ck_dream_item_attempts"),
    )
    op.create_index("dream_items_run_page", "entity_dream_items", ["run_id", "entity_id"])
    op.create_index("dream_items_expired_lease", "entity_dream_items", ["lease_until", "id"])
    op.create_table(
        "entity_dream_tenant_slots",
        sa.Column("tenant_id", uuid_type, sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("lease_until", timestamp), sa.Column("lease_token", sa.Text), sa.Column("worker_id", sa.Text),
        sa.Column("last_served_at", timestamp), sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("dream_tenant_slots_fairness", "entity_dream_tenant_slots", ["last_served_at", "tenant_id"])


def downgrade() -> None:
    op.drop_index("dream_tenant_slots_fairness", table_name="entity_dream_tenant_slots")
    op.drop_table("entity_dream_tenant_slots")
    op.drop_index("dream_items_expired_lease", table_name="entity_dream_items")
    op.drop_index("dream_items_run_page", table_name="entity_dream_items")
    op.drop_table("entity_dream_items")
    op.drop_index("dream_runs_active_unique", table_name="entity_dream_runs")
    op.drop_index("dream_runs_due", table_name="entity_dream_runs")
    op.drop_table("entity_dream_runs")
    op.drop_index("dream_schedule_due", table_name="entity_dream_schedules")
    op.drop_table("entity_dream_schedules")
    op.drop_index("dream_rules_space_status", table_name="entity_dream_rules")
    op.drop_table("entity_dream_rules")
