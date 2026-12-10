from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from migrations.schema import create, drop
revision = "001_spaces"
down_revision = "000_jm_schema"
branch_labels = None
depends_on = None
TABLES = ("tenants", "api_keys", "spaces", "rate_windows")
def upgrade() -> None:
    create(TABLES[:-1], excluded={"tenants": {"recovery_token_hash", "recovery_token_expires", "uq_tenant_email_folded"},
                             "spaces": {"evidence_policy", "ck_space_evidence_policy", "deleted_at", "uq_active_space_name"}})
    op.create_table("rate_windows",
        sa.Column("key_id", UUID(as_uuid=False).with_variant(sa.String(36), "sqlite"), sa.ForeignKey("api_keys.id")),
        sa.Column("minute", sa.DateTime(timezone=True)), sa.Column("used", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("key_id", "minute"), sa.CheckConstraint("used>=0", name="ck_rate_used"))
def downgrade() -> None: drop(TABLES)
