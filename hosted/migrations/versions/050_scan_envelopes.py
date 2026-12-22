"""Give ordinary preview retention ownership of pending source envelopes."""
from alembic import op

revision = "050_scan_envelopes"
down_revision = "049_brain_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE expertise_scans SET payload = (
            SELECT envelope FROM brain_sources WHERE brain_sources.id = expertise_scans.id
        ) WHERE status = 'pending' AND expires_at > CURRENT_TIMESTAMP AND EXISTS (
            SELECT 1 FROM brain_sources WHERE brain_sources.id = expertise_scans.id
        )
    """)
    op.execute("UPDATE brain_sources SET envelope = '{}'")


def downgrade() -> None:
    op.execute("""
        UPDATE brain_sources SET envelope = (
            SELECT payload FROM expertise_scans WHERE expertise_scans.id = brain_sources.id
        ) WHERE EXISTS (
            SELECT 1 FROM expertise_scans WHERE expertise_scans.id = brain_sources.id
            AND status = 'pending' AND expires_at > CURRENT_TIMESTAMP AND payload IS NOT NULL
        )
    """)
    op.execute("UPDATE expertise_scans SET payload = NULL WHERE status = 'pending'")
