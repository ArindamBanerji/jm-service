"""Hosted revision metadata shared by the deployment's Alembic chain."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from jm_hosted.storage.erasure import event_bindings

HEAD = "033_judgment_capital_graduation"


def upgrade_019() -> None:
    connection = op.get_bind()
    op.add_column("tenants", sa.Column("pending_registration_key",
                  UUID(as_uuid=False).with_variant(sa.String(36), "sqlite")))
    index = op.create_table("billing_event_bindings",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("event_id", sa.Text, sa.ForeignKey("billing_events.provider_event_id", ondelete="CASCADE"),
                  primary_key=True))
    op.create_index("billing_event_bindings_event", "billing_event_bindings", ["event_id"])
    op.create_table("jm_journal_admission", sa.Column("id", sa.Integer, primary_key=True),
                    sa.Column("identity", sa.String(36), nullable=False))
    sending = sa.text("state = 'sending'")
    op.create_index("delivery_expired_lease", "deliveries", ["lease_until", "id"],
                    postgresql_where=sending, sqlite_where=sending)
    op.create_index("delivery_hook_state", "deliveries", ["hook_id", "state", "id"])
    events = sa.table("billing_events", sa.column("provider_event_id", sa.Text), sa.column("payload", sa.JSON))
    if connection.dialect.name == "postgresql":
        op.execute("LOCK TABLE billing_events IN SHARE ROW EXCLUSIVE MODE")
    after = None
    while True:
        query = sa.select(events).order_by(events.c.provider_event_id).limit(256)
        if after is not None:
            query = query.where(events.c.provider_event_id > after)
        rows = connection.execute(query).all()
        if not rows:
            break
        for event_id, payload in rows:
            bindings = [{"digest": digest, "event_id": event_id} for digest in event_bindings(payload)]
            if bindings:
                connection.execute(index.insert(), bindings)
        after = rows[-1].provider_event_id
    # Repair the persisted provenance of databases previously round-tripped through 012.
    source = ("json_extract(response, '$.evidence_source')" if connection.dialect.name == "sqlite"
              else "response->>'evidence_source'")
    op.execute(f"UPDATE observations SET evidence_source={source} WHERE evidence_source <> {source}")


def downgrade_019() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        op.execute("LOCK TABLE tenants, webhook_configs, spaces, decisions IN ACCESS EXCLUSIVE MODE")
    checkpoint_version = ("json_extract(scorer_runtime, '$.key_version')" if connection.dialect.name == "sqlite"
                          else "(scorer_runtime->>'key_version')::integer")
    # An older binary cannot authenticate versioned ciphertext or complete an outstanding enrollment.
    incompatible = connection.execute(sa.text(
        "SELECT 1 WHERE EXISTS (SELECT 1 FROM webhook_configs WHERE substr(secret_ciphertext,1,11)=:prefix)"
        " OR EXISTS (SELECT 1 FROM decisions WHERE mac_key_version<>1)"
        f" OR EXISTS (SELECT 1 FROM spaces WHERE {checkpoint_version}<>1)"
        " OR EXISTS (SELECT 1 FROM tenants WHERE pending_registration_key IS NOT NULL)"),
        {"prefix": b"jm-hook-v2:"}).first()
    if incompatible:
        raise RuntimeError("Reconcile versioned keys and pending registrations before downgrading revision 019")
    op.drop_index("delivery_hook_state", table_name="deliveries")
    op.drop_index("delivery_expired_lease", table_name="deliveries")
    op.drop_table("jm_journal_admission")
    op.drop_table("billing_event_bindings")
    op.drop_column("tenants", "pending_registration_key")
