"""Index immutable ledger events in the source transaction, including legacy writers."""
from alembic import op

from migrations.historical_tables import ledger_events

revision = "007_ledger_snapshot"
down_revision = "006_checkout_intents"
branch_labels = None
depends_on = None

# The space lock precedes sequence allocation so a later commit to the same
# space cannot appear below a watermark already visible to a reader.
SOURCES = {
    "decisions": ("NEW.space_id", "NEW.scored_at", "NEW.receipt_id", "NULL"),
    "observations": ("(SELECT space_id FROM decisions WHERE receipt_id = NEW.receipt_id)",
                     "NEW.verified_at", "NEW.receipt_id", "NEW.id"),
}


def upgrade() -> None:
    connection = op.get_bind()
    postgres = connection.dialect.name == "postgresql"
    if postgres:
        op.execute("LOCK TABLE decisions, observations IN SHARE ROW EXCLUSIVE MODE")
    else:
        # Start a SQLite write transaction before DDL (including on legacy sqlite3).
        op.execute("UPDATE decisions SET receipt_id = receipt_id WHERE 0")
    ledger_events.create(connection)
    op.execute("""
        INSERT INTO ledger_events (space_id, at, receipt_id, observation_id)
        SELECT space_id, scored_at, receipt_id, NULL FROM decisions
        UNION ALL
        SELECT d.space_id, o.verified_at, d.receipt_id, o.id
        FROM observations o JOIN decisions d ON d.receipt_id = o.receipt_id
    """)
    for table, (space, at, receipt, observation) in SOURCES.items():
        name = f"ledger_{table}_insert"
        append = f"""INSERT INTO ledger_events (space_id, at, receipt_id, observation_id)
                     VALUES ({space}, {at}, {receipt}, {observation});"""
        if postgres:
            op.execute(f"""CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    PERFORM id FROM spaces WHERE id = {space} FOR NO KEY UPDATE;
                    {append}
                    RETURN NEW;
                END $$""")
            op.execute(f"""CREATE TRIGGER {name} AFTER INSERT ON {table}
                           FOR EACH ROW EXECUTE FUNCTION {name}()""")
        else:
            op.execute(f"CREATE TRIGGER {name} AFTER INSERT ON {table} BEGIN {append} END")


def downgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    for table in SOURCES:
        name = f"ledger_{table}_insert"
        op.execute(f"DROP TRIGGER {name} ON {table}" if postgres else f"DROP TRIGGER {name}")
        if postgres:
            op.execute(f"DROP FUNCTION {name}()")
    op.drop_table("ledger_events")
