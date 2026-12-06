from migrations.schema import create, drop
revision = "002_decisions"
down_revision = "001_spaces"
branch_labels = None
depends_on = None
TABLES = ("decisions", "observations")
def upgrade() -> None:
    create(TABLES, excluded={"observations": {"evidence_source", "ck_observation_evidence_source"}})
def downgrade() -> None: drop(TABLES)
