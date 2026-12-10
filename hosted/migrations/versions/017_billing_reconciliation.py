"""Lease due Paddle callbacks and retain a watermark for each provider stream."""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import Insert as PgInsert, insert as pg_insert
from sqlalchemy.dialects.sqlite import Insert as SQLiteInsert, insert as sqlite_insert

revision = "017_billing_reconciliation"
down_revision = "016_gate_window_index"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    op.add_column("billing_events", sa.Column("attempts", sa.Integer, nullable=False, server_default="0"))
    op.add_column("billing_events", sa.Column("next_attempt_at", sa.DateTime(timezone=True),
                  nullable=False, server_default="1970-01-01 00:00:00"))
    op.add_column("billing_events", sa.Column("review_required", sa.Boolean, nullable=False,
                                             server_default=sa.false()))
    op.execute("UPDATE billing_events SET next_attempt_at=received_at WHERE processed_at IS NULL")
    pending = sa.text("processed_at IS NULL AND review_required IS FALSE")
    op.create_index("billing_events_due", "billing_events", ["next_attempt_at", "provider_event_id"],
                    postgresql_where=pending, sqlite_where=pending)
    marks = op.create_table("billing_watermarks",
        sa.Column("object_type", sa.Text, primary_key=True), sa.Column("object_id", sa.Text, primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.Text, sa.ForeignKey("billing_events.provider_event_id", ondelete="CASCADE"),
                  nullable=False))
    op.create_index("billing_watermarks_event", "billing_watermarks", ["event_id"])
    events = sa.table("billing_events", sa.column("payload", sa.JSON),
                      sa.column("provider_event_id"), sa.column("processed_at"))
    insert: PgInsert | SQLiteInsert = pg_insert(marks) if bind.dialect.name == "postgresql" else sqlite_insert(marks)
    after = None
    while True:
        query = sa.select(events.c.provider_event_id, events.c.payload).where(events.c.processed_at.is_not(None))
        if after is not None:
            query = query.where(events.c.provider_event_id > after)
        page = bind.execute(query.order_by(events.c.provider_event_id).limit(256)).all()
        if not page:
            break
        for event_id, payload in page:
            kind = str(payload.get("event_type", "")).partition(".")[0]
            data = payload.get("data") or {}
            keys = [(kind, data.get("id"))]
            if kind == "transaction":
                keys.append(("transaction.subscription", data.get("subscription_id")))
            for family, identifier in keys:
                if identifier and payload.get("occurred_at"):
                    stamp = datetime.fromisoformat(payload["occurred_at"].replace("Z", "+00:00"))
                    values = dict(occurred_at=stamp.astimezone(timezone.utc), event_id=event_id)
                    bind.execute(insert.values(object_type=family, object_id=identifier,
                        **values).on_conflict_do_update(index_elements=["object_type", "object_id"],
                        set_=values, where=marks.c.occurred_at < values["occurred_at"]))
        after = page[-1].provider_event_id


def downgrade():
    op.drop_table("billing_watermarks")
    op.drop_index("billing_events_due", table_name="billing_events")
    for name in ("review_required", "next_attempt_at", "attempts"):
        op.drop_column("billing_events", name)
