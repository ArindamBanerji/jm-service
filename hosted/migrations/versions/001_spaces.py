from migrations.schema import create, drop
revision = "001_spaces"
down_revision = "000_jm_schema"
branch_labels = None
depends_on = None
TABLES = ("tenants", "api_keys", "spaces", "rate_windows")
def upgrade() -> None:
    create(TABLES, excluded={"tenants": {"recovery_token_hash", "recovery_token_expires"},
                             "spaces": {"evidence_policy", "ck_space_evidence_policy", "deleted_at", "uq_active_space_name"}})
def downgrade() -> None: drop(TABLES)
