"""SQLAlchemy schema shared by the migrations and async store."""
from __future__ import annotations

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, Column, Computed, Date, DateTime,
                        ForeignKey, ForeignKeyConstraint, Index, Integer, LargeBinary, Float,
                        MetaData, Numeric, PrimaryKeyConstraint, String, Table, Text,
                        UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase

metadata = MetaData()
# Global operational logs have no tenant owner and must stay outside tenant erasure.
log_metadata = MetaData()
log_entries = Table("log_entries", log_metadata,
    Column("id", BigInteger().with_variant(Integer(), "sqlite"), primary_key=True),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("severity", Text), Column("message", Text, nullable=False),
    Column("service", Text), Column("deployment_id", Text),
    Column("raw", JSONB().with_variant(JSON(), "sqlite")))
Index("idx_log_entries_received", log_entries.c.received_at.desc())
# Public abuse limits have no tenant owner and are intentionally outside the
# tenant data graph used for erasure and restore replay.
public_metadata = MetaData()
uuid_type = UUID(as_uuid=False).with_variant(String(36), "sqlite")
json_type = JSONB().with_variant(JSON(), "sqlite")
text_array = ARRAY(Text()).with_variant(JSON(), "sqlite")
int_array = ARRAY(Integer()).with_variant(JSON(), "sqlite")
timestamp = DateTime(timezone=True)

tenants = Table("tenants", metadata,
    Column("id", uuid_type, primary_key=True), Column("email", Text, nullable=False, unique=True),
    Column("paddle_customer_id", Text, unique=True),
    Column("zdr", Boolean, nullable=False, server_default=text("false")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("pending_registration_key", uuid_type),
    Column("recovery_token_hash", String(64)), Column("recovery_token_expires", timestamp),
    UniqueConstraint("id", "zdr", name="uq_tenant_zdr"))
Index("uq_tenant_email_folded", func.lower(tenants.c.email), unique=True)
api_keys = Table("api_keys", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, ForeignKey("tenants.id"), nullable=False),
    Column("key_hash", Text, nullable=False, unique=True), Column("role", Text, nullable=False),
    Column("revoked_at", timestamp), CheckConstraint("role IN ('owner','scorer','verifier')", name="ck_key_role"))
Index("api_keys_tenant", api_keys.c.tenant_id)
public_rate_windows = Table("public_rate_windows", public_metadata,
    Column("route", String(64), nullable=False), Column("ip_hash", String(64), nullable=False),
    Column("minute", timestamp, nullable=False), Column("used", Integer, nullable=False),
    PrimaryKeyConstraint("route", "ip_hash", "minute"),
    CheckConstraint("used>0", name="ck_public_rate_used"))
spaces = Table("spaces", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, ForeignKey("tenants.id"), nullable=False),
    Column("name", Text, nullable=False), Column("config", json_type, nullable=False),
    Column("deleted_at", timestamp),
    Column("evidence_policy", Text, nullable=False, server_default=text("'reported'")),
    Column("shape", int_array, nullable=False), Column("tensor_cold", json_type, nullable=False),
    Column("tensor", json_type, nullable=False), Column("revision", BigInteger, nullable=False, server_default=text("0")),
    Column("engine_version", Text, nullable=False), Column("scorer_runtime", json_type), Column("checkpoint_mac", Text),
    UniqueConstraint("tenant_id", "id", name="uq_space_scope"),
    CheckConstraint("revision>=0", name="ck_space_revision"),
    CheckConstraint("evidence_policy IN ('reported','attested_only')", name="ck_space_evidence_policy"),
    CheckConstraint("(scorer_runtime IS NULL) = (checkpoint_mac IS NULL)", name="ck_space_checkpoint"),
    CheckConstraint("cardinality(shape)=3 AND 0<ALL(shape) AND array_position(shape,NULL) IS NULL", name="ck_space_shape").ddl_if(dialect="postgresql"),
    CheckConstraint("jsonb_typeof(tensor)='array' AND jsonb_typeof(tensor_cold)='array'", name="ck_space_tensors").ddl_if(dialect="postgresql"),
    CheckConstraint("jsonb_array_length(tensor)=shape[1]*shape[2]*shape[3] AND jsonb_array_length(tensor_cold)=jsonb_array_length(tensor)", name="ck_space_tensor_size").ddl_if(dialect="postgresql"),
    CheckConstraint("json_array_length(shape)=3 AND json_extract(shape,'$[0]')>0 AND json_extract(shape,'$[1]')>0 AND json_extract(shape,'$[2]')>0", name="ck_space_shape_sqlite").ddl_if(dialect="sqlite"),
    CheckConstraint("json_type(tensor)='array' AND json_type(tensor_cold)='array'", name="ck_space_tensors_sqlite").ddl_if(dialect="sqlite"),
    CheckConstraint("json_array_length(tensor)=json_extract(shape,'$[0]')*json_extract(shape,'$[1]')*json_extract(shape,'$[2]') AND json_array_length(tensor_cold)=json_array_length(tensor)", name="ck_space_tensor_size_sqlite").ddl_if(dialect="sqlite"))
Index("uq_active_space_name", spaces.c.tenant_id, spaces.c.name, unique=True,
      sqlite_where=spaces.c.deleted_at.is_(None), postgresql_where=spaces.c.deleted_at.is_(None))
Index("spaces_tenant_page", spaces.c.tenant_id, spaces.c.id)
rate_windows = Table("rate_windows", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id")), Column("minute", timestamp),
    Column("used", Integer, nullable=False), PrimaryKeyConstraint("tenant_id", "minute"),
    CheckConstraint("used>=0", name="ck_tenant_minute_usage"))
Index("rate_windows_minute", rate_windows.c.minute)
Index("public_rate_windows_minute", public_rate_windows.c.minute)
decisions = Table("decisions", metadata,
    Column("receipt_id", uuid_type, primary_key=True), Column("space_id", uuid_type, ForeignKey("spaces.id"), nullable=False),
    Column("tenant_id", uuid_type, nullable=False), Column("request_key", uuid_type, nullable=False),
    Column("request_hash", Text, nullable=False), Column("mac_key_version", Integer, nullable=False),
    Column("reference_id", String(64), nullable=False), Column("reference_tags", text_array, nullable=False),
    Column("category", Text, nullable=False), Column("factors", json_type),
    Column("entity_id", uuid_type),
    Column("agent_id", uuid_type),
    Column("entity_snapshot", json_type),
    Column("entity_map_revision", BigInteger),
    Column("epoch", Integer, nullable=False, server_default=text("0")),
    Column("epoch_id", uuid_type),
    Column("tenant_zdr", Boolean, nullable=False), Column("action", Text, nullable=False),
    Column("cold_action", Text, nullable=False), Column("score_response", json_type, nullable=False),
    Column("revision", BigInteger, nullable=False), Column("scored_at", timestamp, nullable=False),
    ForeignKeyConstraint(["tenant_id", "tenant_zdr"], ["tenants.id", "tenants.zdr"], name="fk_decision_zdr"),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], name="fk_decision_space"),
    UniqueConstraint("space_id", "request_key", name="uq_decision_request"),
    UniqueConstraint("tenant_id", "receipt_id", name="uq_decision_scope"),
    CheckConstraint("length(reference_id)>0", name="ck_reference_nonempty"),
    CheckConstraint("cardinality(reference_tags)<=5 AND coalesce(array_ndims(reference_tags),1)=1 AND array_position(reference_tags,NULL) IS NULL", name="ck_reference_tags").ddl_if(dialect="postgresql"),
    CheckConstraint("json_type(reference_tags)='array' AND json_array_length(reference_tags)<=5", name="ck_reference_tags_sqlite").ddl_if(dialect="sqlite"),
    CheckConstraint("(tenant_zdr AND factors IS NULL) OR (NOT tenant_zdr AND factors IS NOT NULL AND jsonb_typeof(factors)='array')", name="ck_decision_factors").ddl_if(dialect="postgresql"),
    CheckConstraint("(tenant_zdr AND factors IS NULL) OR (NOT tenant_zdr AND factors IS NOT NULL)", name="ck_decision_factors_sqlite").ddl_if(dialect="sqlite"))
Index("decisions_page", decisions.c.space_id, decisions.c.scored_at, decisions.c.receipt_id)
Index("decisions_gate_window", decisions.c.space_id, decisions.c.category,
      decisions.c.scored_at.desc(), decisions.c.receipt_id.desc())

entities = Table("entities", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE")),
    Column("entity_type", String(64), nullable=False),
    Column("display_name", String(256), nullable=False),
    Column("external_key", String(256)),
    Column("external_id", uuid_type),
    Column("metadata", json_type, nullable=False, server_default=text("'{}'")),
    Column("state", json_type, nullable=False, server_default=text("'{}'")),
    Column("revision", BigInteger, nullable=False, server_default=text("1")),
    Column("last_seq", BigInteger, nullable=False, server_default=text("0")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("updated_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("tenant_id", "entity_type", "external_key", name="uq_entity_tenant_type_key"),
    CheckConstraint("entity_type IN ('person','project','initiative','system','customer')",
                    name="ck_entity_type"))
Index("entities_tenant_page", entities.c.tenant_id, entities.c.id)
Index("entities_tenant_type_page", entities.c.tenant_id, entities.c.entity_type, entities.c.id)
Index("entities_space_type_external", entities.c.space_id, entities.c.entity_type, entities.c.external_id,
      unique=True, sqlite_where=entities.c.space_id.is_not(None),
      postgresql_where=entities.c.space_id.is_not(None))
Index("entities_space_page", entities.c.space_id, entities.c.id)

entity_timeline = Table("entity_timeline", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
    Column("event_type", String(32), nullable=False),
    Column("event_seq", BigInteger),
    Column("source_id", uuid_type),
    Column("event_data", json_type, nullable=False, server_default=text("'{}'")),
    Column("source", String(32), nullable=False),
    Column("receipt_id", uuid_type, ForeignKey("decisions.receipt_id", ondelete="CASCADE")),
    Column("peer_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE")),
    Column("agent_id", uuid_type),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("archived_at", timestamp),
    CheckConstraint("event_type IN ('created','updated','scored','verified','linked','unlinked')",
                    name="ck_entity_timeline_event_type"))
Index("entity_timeline_recent", entity_timeline.c.entity_id,
      entity_timeline.c.created_at.desc(), entity_timeline.c.id.desc())
Index("timeline_event_seq", entity_timeline.c.entity_id, entity_timeline.c.event_seq)
Index("timeline_source", entity_timeline.c.entity_id, entity_timeline.c.source_id)

entity_links = Table("entity_links", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("source_entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
    Column("target_entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
    Column("link_type", String(64), nullable=False),
    Column("confidence", Float),
    Column("metadata", json_type, nullable=False, server_default=text("'{}'")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("tenant_id", "source_entity_id", "target_entity_id", "link_type",
                     name="uq_entity_link"),
    CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
                    name="ck_entity_link_confidence"),
    CheckConstraint("source_entity_id <> target_entity_id", name="ck_entity_link_distinct"))
Index("entity_links_source_page", entity_links.c.source_entity_id, entity_links.c.id)
Index("entity_links_target_page", entity_links.c.target_entity_id, entity_links.c.id)
Index("entity_links_tenant_page", entity_links.c.tenant_id, entity_links.c.id)

entity_config = Table("entity_config", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("factor_map", json_type, nullable=False),
    Column("extractor_version", Integer, nullable=False, server_default=text("1")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("updated_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("entity_id", "space_id", name="uq_entity_config"))
Index("entity_config_space_page", entity_config.c.space_id, entity_config.c.entity_id)
entity_maps = Table("entity_maps", metadata,
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), primary_key=True),
    Column("revision", BigInteger, primary_key=True), Column("definition", json_type, nullable=False),
    Column("created_at", timestamp, nullable=False, server_default=func.now()))
entity_epochs = Table("entity_epochs", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("epoch", Integer, nullable=False),
    Column("state", String(16), nullable=False, server_default=text("'draft'")),
    Column("geometry_hash", String(64), nullable=False),
    Column("categories", json_type, nullable=False), Column("actions", json_type, nullable=False),
    Column("factors", json_type, nullable=False), Column("expressions", json_type, nullable=False),
    Column("prior", json_type, nullable=False), Column("parent_epoch", Integer),
    Column("created_at", timestamp, nullable=False, server_default=func.now()), Column("activated_at", timestamp),
    UniqueConstraint("space_id", "epoch", name="uq_entity_epoch"),
    CheckConstraint("state IN ('draft','active','retired')", name="ck_entity_epoch_state"),
    CheckConstraint("epoch>=0", name="ck_entity_epoch_number"))
Index("entity_epochs_space_page", entity_epochs.c.space_id, entity_epochs.c.epoch)
Index("entity_epochs_active", entity_epochs.c.space_id, unique=True,
      sqlite_where=entity_epochs.c.state == "active", postgresql_where=entity_epochs.c.state == "active")
entity_checkpoints = Table("entity_checkpoints", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("epoch", Integer, nullable=False), Column("geometry_hash", String(64), nullable=False),
    Column("state", json_type, nullable=False), Column("mac", String(64), nullable=False),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("space_id", "epoch", name="uq_entity_checkpoint"))
Index("entity_checkpoints_space_epoch", entity_checkpoints.c.space_id, entity_checkpoints.c.epoch)
entity_hooks = Table("entity_hooks", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE")),
    Column("epoch", Integer, nullable=False), Column("hook_type", String(64), nullable=False),
    Column("source_receipt_id", uuid_type, ForeignKey("decisions.receipt_id", ondelete="CASCADE"), nullable=False),
    Column("source_observation_id", uuid_type, ForeignKey("observations.id", ondelete="CASCADE")),
    Column("source_watermark", timestamp), Column("payload", json_type, nullable=False),
    Column("applies_to_epoch", Boolean, nullable=False, server_default=text("true")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("space_id", "source_receipt_id", "hook_type", name="uq_entity_hook_receipt_type"))
Index("entity_hooks_entity_page", entity_hooks.c.entity_id, entity_hooks.c.created_at, entity_hooks.c.id)
Index("entity_hooks_space_epoch", entity_hooks.c.space_id, entity_hooks.c.epoch, entity_hooks.c.id)
entity_write_windows = Table("entity_write_windows", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
    Column("minute", timestamp, primary_key=True), Column("used", Integer, nullable=False, server_default=text("0")),
    CheckConstraint("used>=0", name="ck_entity_window_used"))
Index("entity_windows_prune", entity_write_windows.c.minute, entity_write_windows.c.tenant_id)
observations = Table("observations", metadata,
    Column("id", uuid_type, primary_key=True), Column("receipt_id", uuid_type, ForeignKey("decisions.receipt_id"), nullable=False),
    Column("evidence_id", Text, nullable=False), Column("evidence_hash", Text, nullable=False),
    Column("observed_at", timestamp, nullable=False), Column("verified_at", timestamp, nullable=False),
    Column("oracle_version", Text, nullable=False), Column("verdict", Text, nullable=False),
    Column("evidence_source", Text, nullable=False, server_default=text("'attested'")),
    Column("executed_action", Text, nullable=False), Column("resolved_action", Text),
    Column("response", json_type, nullable=False), Column("epoch", Integer, nullable=False, server_default=text("0")),
    UniqueConstraint("receipt_id", "evidence_id", name="uq_evidence"),
    CheckConstraint("verdict IN ('CONFIRM','OVERRIDE','NO_LABEL')", name="ck_verdict"),
    CheckConstraint("evidence_source IN ('reported','attested')", name="ck_observation_evidence_source"),
    CheckConstraint("(verdict='NO_LABEL')=(resolved_action IS NULL)", name="ck_resolved_action"))
Index("one_final_label", observations.c.receipt_id, unique=True, postgresql_where=observations.c.verdict != "NO_LABEL", sqlite_where=observations.c.verdict != "NO_LABEL")
Index("observations_receipt", observations.c.receipt_id, observations.c.verified_at, observations.c.id)
ledger_events = Table("ledger_events", metadata,
    Column("seq", BigInteger().with_variant(Integer(), "sqlite"), primary_key=True),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("at", timestamp, nullable=False),
    Column("receipt_id", uuid_type, ForeignKey("decisions.receipt_id", ondelete="CASCADE"), nullable=False),
    Column("observation_id", uuid_type, ForeignKey("observations.id", ondelete="CASCADE")),
    Column("event_id", uuid_type, Computed("coalesce(observation_id, receipt_id)", persisted=True)),
    Column("kind", Text, Computed("CASE WHEN observation_id IS NULL THEN 'score' ELSE 'verification' END", persisted=True)),
    sqlite_autoincrement=True)
Index("ledger_snapshot", ledger_events.c.space_id, ledger_events.c.seq)
Index("ledger_page", ledger_events.c.space_id, ledger_events.c.at, ledger_events.c.event_id,
      ledger_events.c.kind, ledger_events.c.seq)
webhook_configs = Table("webhook_configs", metadata,
    Column("id", uuid_type, primary_key=True), Column("space_id", uuid_type, ForeignKey("spaces.id"), nullable=False),
    Column("url", Text, nullable=False), Column("secret_ciphertext", LargeBinary, nullable=False),
    Column("events", json_type, nullable=False), Column("active", Boolean, nullable=False, server_default=text("true")))
Index("webhook_space", webhook_configs.c.space_id, webhook_configs.c.id)
deliveries = Table("deliveries", metadata,
    Column("id", uuid_type, primary_key=True), Column("hook_id", uuid_type, ForeignKey("webhook_configs.id"), nullable=False),
    Column("observation_id", uuid_type, ForeignKey("observations.id"), nullable=False),
    Column("payload", json_type, nullable=False), Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("due_at", timestamp, nullable=False), Column("lease_until", timestamp), Column("state", Text, nullable=False),
    UniqueConstraint("hook_id", "observation_id", name="uq_delivery"))
Index("deliveries_due", deliveries.c.state, deliveries.c.due_at)
Index("delivery_expired_lease", deliveries.c.lease_until, deliveries.c.id,
      sqlite_where=deliveries.c.state == "sending", postgresql_where=deliveries.c.state == "sending")
Index("delivery_hook_state", deliveries.c.hook_id, deliveries.c.state, deliveries.c.id)
billing_accounts = Table("billing_accounts", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id"), primary_key=True),
    Column("paddle_subscription_id", Text, unique=True), Column("account_status", Text, nullable=False, server_default=text("'active'")),
    Column("checkout_operation_id", uuid_type), Column("checkout_url", Text), Column("checkout_transaction_id", Text),
    Column("writable_space", uuid_type), Column("pending_plan", Text), Column("effective_at", timestamp),
    Column("spend_cap_usd", Numeric(12, 2), server_default=text("50.00")),
    Column("spend_cap_alert_pct", Numeric(5, 4), nullable=False, server_default=text("0.80")),
    Column("allowed_cidrs", text_array),
    CheckConstraint("pending_plan IN ('free','pro','scale')", name="ck_pending_plan"),
    CheckConstraint("spend_cap_usd IS NULL OR spend_cap_usd >= 0", name="ck_spend_cap"),
    CheckConstraint("spend_cap_alert_pct > 0 AND spend_cap_alert_pct <= 1", name="ck_spend_cap_alert"),
    ForeignKeyConstraint(["tenant_id", "writable_space"], ["spaces.tenant_id", "spaces.id"], name="fk_billing_space"))
retired_subscriptions = Table("retired_subscriptions", metadata,
    Column("subscription_id", Text, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id"), nullable=False))
Index("retired_subscriptions_tenant", retired_subscriptions.c.tenant_id)
checkout_intents = Table("checkout_intents", metadata,
    Column("transaction_id", Text, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id"), nullable=False),
    Column("customer_id", Text, nullable=False), Column("price_id", Text, nullable=False),
    Column("subscription_id", Text, unique=True), Column("created_at", timestamp, nullable=False))
Index("checkout_intents_tenant", checkout_intents.c.tenant_id)
monthly_usage = Table("monthly_usage", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id")), Column("month", Date),
    Column("plan", Text, nullable=False, server_default=text("'free'")), Column("scored", BigInteger, nullable=False, server_default=text("0")),
    Column("verified", BigInteger, nullable=False, server_default=text("0")),
    Column("unit_usd", Numeric(12, 8), nullable=False), PrimaryKeyConstraint("tenant_id", "month"),
    CheckConstraint("plan IN ('free','pro','scale')", name="ck_usage_plan"),
    CheckConstraint("unit_usd>=0", name="ck_usage_unit"),
    CheckConstraint("extract(day from month)=1", name="ck_usage_month").ddl_if(dialect="postgresql"),
    CheckConstraint("strftime('%d',month)='01'", name="ck_usage_month_sqlite").ddl_if(dialect="sqlite"))
billing_events = Table("billing_events", metadata,
    Column("provider_event_id", Text, primary_key=True), Column("payload", json_type, nullable=False),
    Column("received_at", timestamp, nullable=False), Column("processed_at", timestamp),
    Column("next_attempt_at", timestamp, nullable=False, server_default=text("'1970-01-01 00:00:00'")),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("review_required", Boolean, nullable=False, server_default=text("false")))
pending_billing = billing_events.c.processed_at.is_(None) & billing_events.c.review_required.is_(False)
Index("billing_events_due", billing_events.c.next_attempt_at, billing_events.c.provider_event_id,
      postgresql_where=pending_billing, sqlite_where=pending_billing)
# Each watermark is owned by its source journal event and erased with it.
billing_watermarks = Table("billing_watermarks", MetaData(),
    Column("object_type", Text, primary_key=True), Column("object_id", Text, primary_key=True),
    Column("occurred_at", timestamp, nullable=False),
    Column("event_id", Text, ForeignKey(billing_events.c.provider_event_id, ondelete="CASCADE"), nullable=False))
Index("billing_watermarks_event", billing_watermarks.c.event_id)
event_binding_index = Table("billing_event_bindings", billing_watermarks.metadata,
    Column("digest", String(64), primary_key=True),
    Column("event_id", Text, ForeignKey(billing_events.c.provider_event_id, ondelete="CASCADE"), primary_key=True))
Index("billing_event_bindings_event", event_binding_index.c.event_id)
journal_admission = Table("jm_journal_admission", billing_watermarks.metadata,
    Column("id", Integer, primary_key=True), Column("identity", String(36), nullable=False))
meter_outbox = Table("meter_outbox", metadata,
    Column("receipt_id", uuid_type, ForeignKey("decisions.receipt_id"), primary_key=True),
    Column("tenant_id", uuid_type, nullable=False), Column("month", Date, nullable=False),
    Column("quantity", Integer, nullable=False), Column("plan", Text, nullable=False),
    Column("unit_usd", Numeric(12, 8), nullable=False), Column("state", Text, nullable=False),
    Column("due_at", timestamp, nullable=False), Column("lease_until", timestamp),
    ForeignKeyConstraint(["tenant_id", "receipt_id"], ["decisions.tenant_id", "decisions.receipt_id"], name="fk_meter_decision"),
    ForeignKeyConstraint(["tenant_id", "month"], ["monthly_usage.tenant_id", "monthly_usage.month"], name="fk_meter_usage"),
    CheckConstraint("plan IN ('free','pro','scale')", name="ck_meter_plan"),
    CheckConstraint("quantity=1", name="ck_meter_quantity"), CheckConstraint("unit_usd>=0", name="ck_meter_unit"))
Index("meter_due", meter_outbox.c.state, meter_outbox.c.due_at)
billing_batches = Table("billing_batches", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, nullable=False),
    Column("month", Date, nullable=False), Column("amount_cents", BigInteger, nullable=False),
    Column("carry_out_usd", Numeric(12, 8), nullable=False), Column("state", Text, nullable=False),
    Column("paddle_transaction_id", Text, unique=True), Column("writeoff_reason", Text),
    Column("writeoff_usd", Numeric(12, 8)),
    Column("cancellation_event_id", Text, ForeignKey("billing_events.provider_event_id")),
    UniqueConstraint("tenant_id", "month", name="uq_batch_month"),
    ForeignKeyConstraint(["tenant_id", "month"], ["monthly_usage.tenant_id", "monthly_usage.month"], name="fk_batch_usage"),
    CheckConstraint("amount_cents>=0", name="ck_batch_amount"),
    CheckConstraint("carry_out_usd>=0 AND carry_out_usd<0.01", name="ck_batch_carry"),
    CheckConstraint("writeoff_usd IS NULL OR writeoff_usd>=0", name="ck_batch_writeoff"))
audit_operations = Table("audit_operations", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id"), nullable=False),
    Column("seq", BigInteger, nullable=False), Column("occurred_at", timestamp, nullable=False),
    Column("operation", Text, nullable=False), Column("object_id", uuid_type),
    Column("previous_digest", String(64), nullable=False), Column("digest", String(64), nullable=False),
    PrimaryKeyConstraint("tenant_id", "seq"), CheckConstraint("seq>0", name="ck_audit_seq"))

class Base(DeclarativeBase):
    metadata = metadata

class Tenant(Base): __table__ = tenants
class ApiKey(Base): __table__ = api_keys
class Space(Base): __table__ = spaces
class RateWindow(Base): __table__ = rate_windows
class Decision(Base): __table__ = decisions
class Observation(Base): __table__ = observations
class Webhook(Base): __table__ = webhook_configs
class WebhookDelivery(Base): __table__ = deliveries
class BillingAccount(Base): __table__ = billing_accounts
class CheckoutIntent(Base): __table__ = checkout_intents
class MonthlyUsage(Base): __table__ = monthly_usage
class BillingEvent(Base): __table__ = billing_events
class MeterOutbox(Base): __table__ = meter_outbox
class Invoice(Base): __table__ = billing_batches
class AuditOperation(Base): __table__ = audit_operations
