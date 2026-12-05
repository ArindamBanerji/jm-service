from migrations.schema import create, drop
revision = "003_webhooks"
down_revision = "002_decisions"
branch_labels = None
depends_on = None
TABLES = ("webhook_configs", "deliveries")
def upgrade() -> None: create(TABLES)
def downgrade() -> None: drop(TABLES)
