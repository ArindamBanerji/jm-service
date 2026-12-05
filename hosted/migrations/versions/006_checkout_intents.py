from migrations.schema import create, drop

revision = "006_checkout_intents"
down_revision = "005_data_safety"
branch_labels = None
depends_on = None

TABLES = ("checkout_intents",)

def upgrade() -> None:
    create(TABLES)

def downgrade() -> None:
    drop(TABLES)
