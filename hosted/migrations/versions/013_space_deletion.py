"""Release names and quota when a space is deleted, retaining its history."""
from alembic import op
import sqlalchemy as sa

revision = "013_space_deletion"
down_revision = "012_evidence_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("spaces") as batch:
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True)))
        batch.drop_constraint("uq_space_name", type_="unique")
    active = sa.text("deleted_at IS NULL")
    op.create_index("uq_active_space_name", "spaces", ["tenant_id", "name"],
                    unique=True, sqlite_where=active, postgresql_where=active)


def downgrade() -> None:
    # Older applications expose every space. Refuse to resurrect deleted data.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""DO $$ BEGIN
            LOCK TABLE spaces IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT FROM spaces WHERE deleted_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade with deleted spaces';
            END IF;
        END $$""")
    elif op.get_bind().scalar(
            sa.text("SELECT count(*) FROM spaces WHERE deleted_at IS NOT NULL")):
        raise RuntimeError("Cannot downgrade with deleted spaces")
    op.drop_index("uq_active_space_name", table_name="spaces")
    with op.batch_alter_table("spaces") as batch:
        batch.create_unique_constraint("uq_space_name", ["tenant_id", "name"])
        batch.drop_column("deleted_at")
