from migrations.schema import create, drop
from alembic import op
revision = "005_data_safety"
down_revision = "004_usage"
branch_labels = None
depends_on = None
TABLES = ("audit_operations",)
def upgrade() -> None:
    create(TABLES)
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION deny_tenant_zdr_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN IF NEW.zdr IS DISTINCT FROM OLD.zdr THEN RAISE EXCEPTION 'tenant zdr is immutable'; END IF;
        RETURN NEW; END $$""")
        op.execute("CREATE TRIGGER tenant_zdr_immutable BEFORE UPDATE OF zdr ON tenants FOR EACH ROW EXECUTE FUNCTION deny_tenant_zdr_update()")
    else:
        op.execute("""CREATE TRIGGER tenant_zdr_immutable BEFORE UPDATE OF zdr ON tenants
        WHEN NEW.zdr <> OLD.zdr BEGIN SELECT RAISE(ABORT, 'tenant zdr is immutable'); END""")

def downgrade() -> None:
    op.execute("DROP TRIGGER tenant_zdr_immutable" if op.get_bind().dialect.name != "postgresql" else
               "DROP TRIGGER tenant_zdr_immutable ON tenants")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION deny_tenant_zdr_update()")
    drop(TABLES)
