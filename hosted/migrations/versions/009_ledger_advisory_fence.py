"""Fence ledger commits without locking the scored centroid row."""
from alembic import op

revision = "009_ledger_advisory_fence"
down_revision = "008_billing_guardrails"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    # The transaction-scoped advisory fence orders event sequence allocation
    # and commits for one space while leaving its scorer row readable.
    op.execute("""CREATE OR REPLACE FUNCTION ledger_decisions_insert() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtextextended(NEW.space_id::text, 0));
            INSERT INTO ledger_events (space_id, at, receipt_id, observation_id)
                VALUES (NEW.space_id, NEW.scored_at, NEW.receipt_id, NULL);
            RETURN NEW;
        END $$""")
    op.execute("""CREATE OR REPLACE FUNCTION ledger_observations_insert() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE event_space uuid;
        BEGIN
            SELECT space_id INTO event_space FROM decisions WHERE receipt_id = NEW.receipt_id;
            PERFORM pg_advisory_xact_lock(hashtextextended(event_space::text, 0));
            INSERT INTO ledger_events (space_id, at, receipt_id, observation_id)
                VALUES (event_space, NEW.verified_at, NEW.receipt_id, NEW.id);
            RETURN NEW;
        END $$""")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""CREATE OR REPLACE FUNCTION ledger_decisions_insert() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM id FROM spaces WHERE id = NEW.space_id FOR NO KEY UPDATE;
            INSERT INTO ledger_events (space_id, at, receipt_id, observation_id)
                VALUES (NEW.space_id, NEW.scored_at, NEW.receipt_id, NULL);
            RETURN NEW;
        END $$""")
    op.execute("""CREATE OR REPLACE FUNCTION ledger_observations_insert() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE event_space uuid;
        BEGIN
            SELECT space_id INTO event_space FROM decisions WHERE receipt_id = NEW.receipt_id;
            PERFORM id FROM spaces WHERE id = event_space FOR NO KEY UPDATE;
            INSERT INTO ledger_events (space_id, at, receipt_id, observation_id)
                VALUES (event_space, NEW.verified_at, NEW.receipt_id, NEW.id);
            RETURN NEW;
        END $$""")
