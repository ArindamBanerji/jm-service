"""Per-space evidence requirements and durable observation provenance."""
from alembic import op
import sqlalchemy as sa

revision = "012_evidence_policy"
down_revision = "011_c6_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        # SQLite supports an inline CHECK on ADD COLUMN; a batch table rebuild
        # cannot safely copy the generated ledger-dependent columns here.
        op.add_column("spaces", sa.Column("evidence_policy", sa.Text(),
            sa.CheckConstraint("evidence_policy IN ('reported','attested_only')",
                               name="ck_space_evidence_policy"),
            nullable=False, server_default=sa.text("'reported'")))
        op.add_column("observations", sa.Column("evidence_source", sa.Text(),
            sa.CheckConstraint("evidence_source IN ('reported','attested')",
                               name="ck_observation_evidence_source"),
            nullable=False, server_default=sa.text("'attested'")))
        op.execute("UPDATE observations SET response = json_set(response, "
                   "'$.evidence_source', 'attested', '$.gate.evidence_basis', 'attested', "
                   "'$.gate.reported_count', 0, '$.gate.attested_count', "
                   "json_extract(response, '$.gate.verified')) "
                   "WHERE json_type(response, '$.evidence_source') IS NULL")
    else:
        op.add_column("spaces", sa.Column("evidence_policy", sa.Text(), nullable=False,
                                           server_default=sa.text("'reported'")))
        op.add_column("observations", sa.Column("evidence_source", sa.Text(), nullable=False,
                                                 server_default=sa.text("'attested'")))
        op.create_check_constraint("ck_space_evidence_policy", "spaces",
                                   "evidence_policy IN ('reported','attested_only')")
        op.create_check_constraint("ck_observation_evidence_source", "observations",
                                   "evidence_source IN ('reported','attested')")
        op.execute("UPDATE observations SET response = response || "
                   "jsonb_build_object('evidence_source', 'attested', 'gate', "
                   "(response->'gate') || jsonb_build_object(" 
                   "'evidence_basis', 'attested', 'reported_count', 0, "
                   "'attested_count', (response->'gate'->>'verified')::integer)) "
                   "WHERE NOT response ? 'evidence_source'")
    source = ("json_extract(response, '$.evidence_source')" if op.get_bind().dialect.name == "sqlite"
              else "response->>'evidence_source'")
    op.execute(f"UPDATE observations SET evidence_source = {source} WHERE {source} IS NOT NULL")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("LOCK TABLE spaces IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT 1 FROM spaces WHERE evidence_policy='attested_only' LIMIT 1")):
        raise RuntimeError("Cannot downgrade with attested-only spaces")
    # Keep provenance in response JSON across a schema rollback so a later
    # upgrade does not relabel reported evidence as attested.
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("ck_observation_evidence_source", "observations", type_="check")
        op.drop_constraint("ck_space_evidence_policy", "spaces", type_="check")
    op.drop_column("observations", "evidence_source")
    if op.get_bind().dialect.name == "sqlite":
        # A later SQLite batch migration may have promoted the inline CHECK to a table CHECK.
        with op.batch_alter_table("spaces") as batch:
            batch.drop_constraint("ck_space_evidence_policy", type_="check")
            batch.drop_column("evidence_policy")
    else:
        op.drop_column("spaces", "evidence_policy")
