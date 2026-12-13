"""Retain immutable edge and neighbor provenance across unlinking."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from jm_hosted.safety.entity_keys import seal, open_sealed

revision = "026_entity_dependencies"
down_revision = "025_entity_dream"
branch_labels = None
depends_on = None


def _convert_metadata(*, encrypt: bool) -> None:
    uid = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
    edges = sa.table("entity_links", sa.column("id", uid), sa.column("tenant_id", uid), sa.column("metadata", sa.JSON))
    conn = op.get_bind()
    after = None
    while True:
        query = sa.select(edges).order_by(edges.c.id).limit(64)
        if after is not None:
            query = query.where(edges.c.id > after)
        rows = conn.execute(query).mappings().all()
        if not rows:
            break
        for row in rows:
            key, tenant = str(row["id"]), str(row["tenant_id"])
            metadata = row["metadata"]
            if encrypt:
                metadata = seal({"edge_id": key, "metadata": metadata}, tenant, f"edge.{key}")
            elif metadata.get("alg") == "jm-entity-v1":
                bound = open_sealed(metadata, tenant, f"edge.{key}")
                if bound.get("edge_id") != key:
                    raise ValueError("Edge metadata context mismatch")
                metadata = bound["metadata"]
            conn.execute(edges.update().where(edges.c.id == key).values(metadata=metadata))
        after = rows[-1]["id"]


def upgrade() -> None:
    uid = UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")
    for name, endpoint in (("edge_out_typed", "source_entity_id"), ("edge_in_typed", "target_entity_id")):
        op.create_index(name, "entity_links", ["tenant_id", endpoint, "link_type", "id"])
    op.create_table("entity_dependencies",
        sa.Column("receipt_id", uid, sa.ForeignKey("decisions.receipt_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("edge_id", uid, primary_key=True),
        sa.Column("tenant_id", uid, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("source_id", uid, sa.ForeignKey("entities.id"), nullable=False),
        sa.Column("source_revision", sa.BigInteger, nullable=False),
        sa.Column("edge_revision", sa.BigInteger, nullable=False))
    op.create_index("dependency_subject", "entity_dependencies", ["tenant_id", "source_id", "receipt_id"])
    _convert_metadata(encrypt=True)
    # Preserve existing unscoped links. All newly inserted endpoints must agree
    # on ownership and scope, including writes through bulk SQL.
    invalid = """NOT EXISTS (SELECT 1 FROM entities a JOIN entities b ON b.id=NEW.target_entity_id
        WHERE a.id=NEW.source_entity_id AND a.tenant_id=NEW.tenant_id AND b.tenant_id=NEW.tenant_id
        AND (a.space_id=b.space_id OR (a.space_id IS NULL AND b.space_id IS NULL)))"""
    if op.get_bind().dialect.name == "sqlite":
        op.execute(f"""CREATE TRIGGER edge_scope BEFORE INSERT ON entity_links WHEN {invalid}
            BEGIN SELECT RAISE(ABORT, 'invalid edge scope'); END""")
        op.execute("""CREATE TRIGGER immutable_edge BEFORE UPDATE ON entity_links
            BEGIN SELECT RAISE(ABORT, 'replace the edge to change it'); END""")
    else:
        op.execute(f"""CREATE FUNCTION check_entity_edge() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF TG_OP='UPDATE' OR {invalid} THEN RAISE EXCEPTION 'invalid edge mutation'; END IF;
            RETURN NEW; END $$""")
        op.execute("""CREATE TRIGGER edge_scope BEFORE INSERT OR UPDATE ON entity_links
            FOR EACH ROW EXECUTE FUNCTION check_entity_edge()""")


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM entity_dependencies LIMIT 1")).first():
        raise RuntimeError("Dependent receipts require erasure before downgrade")
    if op.get_bind().dialect.name == "sqlite":
        op.execute("DROP TRIGGER immutable_edge")
        op.execute("DROP TRIGGER edge_scope")
    else:
        op.execute("DROP TRIGGER edge_scope ON entity_links")
        op.execute("DROP FUNCTION check_entity_edge()")
    _convert_metadata(encrypt=False)
    op.drop_table("entity_dependencies")
    for name in ("edge_in_typed", "edge_out_typed"):
        op.drop_index(name, table_name="entity_links")
