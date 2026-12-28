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

eval_agents = Table("eval_agents", metadata,
    Column("agent_id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(128), nullable=False), Column("version", String(64), nullable=False),
    Column("owner", String(128), nullable=False), Column("deployment_env", String(64), nullable=False),
    Column("description", String(500)), Column("is_active", Boolean, nullable=False),
    Column("created_at", timestamp, nullable=False), Column("updated_at", timestamp, nullable=False))

tasks = Table("tasks", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, nullable=False),
    Column("space_id", uuid_type, nullable=False),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"),
    Column("agent_id", uuid_type, ForeignKey("eval_agents.agent_id")),
    Column("name", String(128), nullable=False), Column("metadata", json_type, nullable=False),
    Column("status", String(10), nullable=False),
    CheckConstraint("status IN ('open','completed','failed','partial')", name="ck_task_status"),
    Column("created_at", timestamp, nullable=False), Column("completed_at", timestamp),
    Column("expected_steps", Integer), Column("decision_count", Integer, nullable=False),
    Column("verified_count", Integer, nullable=False), Column("verified_correct", Integer, nullable=False))
Index("ix_tasks_space_page", tasks.c.tenant_id, tasks.c.space_id, tasks.c.id)

tenants = Table("tenants", metadata,
    Column("id", uuid_type, primary_key=True), Column("email", Text, nullable=False, unique=True),
    Column("paddle_customer_id", Text, unique=True),
    Column("zdr", Boolean, nullable=False, server_default=text("false")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("pending_registration_key", uuid_type),
    Column("old_key_hash", String(64)), Column("old_key_expires_at", timestamp),
    Column("recovery_token_hash", String(64)), Column("recovery_token_expires", timestamp),
    UniqueConstraint("id", "zdr", name="uq_tenant_zdr"))
Index("uq_tenant_email_folded", func.lower(tenants.c.email), unique=True)
api_keys = Table("api_keys", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, ForeignKey("tenants.id"), nullable=False),
    Column("key_hash", Text, nullable=False, unique=True), Column("role", Text, nullable=False),
    Column("rotation_expires_at", timestamp), Column("rotation_parent_id", uuid_type),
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
    Column("created_at", timestamp),
    Column("effective_from", Date), Column("effective_until", Date),
    Column("first_gate_open_decisions", BigInteger),
    Column("scorer_type", String(7), nullable=False, server_default="profile"),
    Column("prototypes_per_category", Integer, nullable=False, server_default="3"),
    Column("scorer_reset_at", timestamp),
    Column("evidence_policy", Text, nullable=False, server_default=text("'reported'")),
    Column("shape", int_array, nullable=False), Column("tensor_cold", json_type, nullable=False),
    Column("tensor", json_type, nullable=False), Column("revision", BigInteger, nullable=False, server_default=text("0")),
    Column("engine_version", Text, nullable=False), Column("scorer_runtime", json_type), Column("checkpoint_mac", Text),
    Column("expertise_policy", json_type),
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

expertise_scans = Table("expertise_scans", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, nullable=False), Column("space_id", uuid_type, nullable=False),
    Column("request_key", uuid_type), Column("digest", String(64), nullable=False),
    Column("day", Date, nullable=False), Column("expires_at", timestamp, nullable=False),
    Column("status", String(12), nullable=False), Column("payload", json_type),
    Column("replay_binding", json_type),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"),
    UniqueConstraint("tenant_id", "space_id", "request_key"))
Index("expertise_scan_day", expertise_scans.c.space_id, expertise_scans.c.day)
Index("expertise_scan_expiry", expertise_scans.c.expires_at)

# BrainEngine jobs retain reference metadata. The source envelope has its own TTL.
brain_jobs = Table("brain_jobs", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type),
    Column("job_type", String(32), nullable=False),
    Column("payload", json_type, nullable=False, server_default="{}"),
    Column("priority", Integer, nullable=False, server_default="5"),
    Column("status", String(12), nullable=False, server_default="pending"),
    Column("dedup_key", String(256), unique=True),
    Column("run_at", timestamp, nullable=False, server_default=func.now()), Column("started_at", timestamp),
    Column("completed_at", timestamp), Column("heartbeat_at", timestamp),
    Column("lease_token", uuid_type), Column("attempts", Integer, nullable=False, server_default="0"),
    Column("max_attempts", Integer, nullable=False, server_default="3"), Column("error", String(64)),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("adapter", String(16)), Column("period", Date),
    Column("source_ref", uuid_type), Column("source_version", Integer),
    Column("source_hash", String(64)), Column("input_digest", String(64)), Column("context_hash", String(64)), Column("expires_at", timestamp),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"),
    CheckConstraint("status IN ('pending','running','done','failed')"),
    CheckConstraint("attempts >= 0 AND max_attempts > 0"))
Index("brain_jobs_pending", brain_jobs.c.run_at, brain_jobs.c.priority,
      postgresql_where=brain_jobs.c.status == "pending", sqlite_where=brain_jobs.c.status == "pending")
Index("brain_jobs_active", brain_jobs.c.status, brain_jobs.c.tenant_id, brain_jobs.c.adapter)
Index("uq_brain_job_scope", brain_jobs.c.tenant_id, brain_jobs.c.space_id, brain_jobs.c.id, unique=True)
Index("brain_jobs_source", brain_jobs.c.tenant_id, brain_jobs.c.space_id, brain_jobs.c.source_ref,
      brain_jobs.c.source_version)

brain_sources = Table("brain_sources", metadata,
    Column("id", uuid_type, ForeignKey("brain_jobs.id", ondelete="CASCADE"), primary_key=True),
    Column("tenant_id", uuid_type, nullable=False), Column("space_id", uuid_type, nullable=False),
    Column("envelope", json_type, nullable=False), Column("expires_at", timestamp, nullable=False),
    ForeignKeyConstraint(["tenant_id", "space_id", "id"], ["brain_jobs.tenant_id", "brain_jobs.space_id", "brain_jobs.id"],
                         name="fk_brain_source_job_scope", ondelete="CASCADE"))
Index("brain_sources_expiry", brain_sources.c.expires_at)

brain_scan_keys = Table("brain_scan_keys", metadata,
    Column("tenant_id", uuid_type, primary_key=True), Column("space_id", uuid_type, primary_key=True),
    Column("request_key", uuid_type, primary_key=True),
    Column("scan_id", uuid_type, ForeignKey("brain_jobs.id", ondelete="CASCADE"), nullable=False),
    ForeignKeyConstraint(["tenant_id", "space_id", "scan_id"], ["brain_jobs.tenant_id", "brain_jobs.space_id", "brain_jobs.id"],
                         name="fk_brain_key_job_scope", ondelete="CASCADE"))

brain_scan_budget = Table("brain_scan_budget", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
    Column("period", Date, primary_key=True), Column("used", Integer, nullable=False),
    CheckConstraint("used >= 0"))

brain_jobs_archive = Table("brain_jobs_archive", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type), Column("job_type", String(32), nullable=False),
    Column("status", String(12), nullable=False), Column("attempts", Integer, nullable=False),
    Column("completed_at", timestamp, nullable=False))

expertise_hints = Table("expertise_hints", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, nullable=False),
    Column("space_id", uuid_type, nullable=False), Column("entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
    Column("source_identity", String(64), nullable=False), Column("content_digest", String(64), nullable=False),
    Column("day", Date, nullable=False), Column("expires_at", timestamp, nullable=False), Column("payload", json_type, nullable=False),
    ForeignKeyConstraint(["tenant_id","space_id"], ["spaces.tenant_id","spaces.id"], ondelete="CASCADE"),
    UniqueConstraint("tenant_id","space_id","source_identity"), UniqueConstraint("tenant_id","space_id","id"))
Index("expertise_hint_entity_day", expertise_hints.c.space_id, expertise_hints.c.entity_id, expertise_hints.c.day)
Index("expertise_hint_expiry", expertise_hints.c.expires_at)

expertise_replays = Table("expertise_replays", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, nullable=False),
    Column("space_id", uuid_type, nullable=False), Column("request_key", uuid_type, nullable=False),
    Column("digest", String(64), nullable=False), Column("receipt_id", uuid_type, nullable=False),
    ForeignKeyConstraint(["tenant_id","space_id","receipt_id"], ["expertise_hints.tenant_id","expertise_hints.space_id","expertise_hints.id"], ondelete="CASCADE"),
    UniqueConstraint("tenant_id","space_id","request_key"))
Index("expertise_replay_receipt", expertise_replays.c.receipt_id)

expertise_reviews = Table("expertise_reviews", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, nullable=False), Column("space_id", uuid_type, nullable=False),
    Column("receipt_id", uuid_type, nullable=False),
    Column("evidence_key", String(64), nullable=False), Column("request_digest", String(64), nullable=False),
    Column("final_slot", String(8)), Column("payload", json_type, nullable=False),
    ForeignKeyConstraint(["tenant_id", "space_id", "receipt_id"],
                         ["expertise_hints.tenant_id", "expertise_hints.space_id", "expertise_hints.id"],
                         ondelete="CASCADE"),
    UniqueConstraint("receipt_id", "evidence_key"), UniqueConstraint("receipt_id", "final_slot"))

expertise_dependencies = Table("expertise_dependencies", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, nullable=False),
    Column("space_id", uuid_type, nullable=False), Column("receipt_id", uuid_type, nullable=False),
    Column("entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
    ForeignKeyConstraint(["tenant_id","space_id","receipt_id"], ["expertise_hints.tenant_id","expertise_hints.space_id","expertise_hints.id"], ondelete="CASCADE"),
    UniqueConstraint("receipt_id","entity_id"))
Index("expertise_dependency_subject", expertise_dependencies.c.tenant_id, expertise_dependencies.c.space_id, expertise_dependencies.c.entity_id)

expertise_capacity = Table("expertise_capacity", metadata,
    Column("id", uuid_type, primary_key=True), Column("tenant_id", uuid_type, nullable=False),
    Column("space_id", uuid_type, nullable=False), Column("day", Date, nullable=False), Column("used", Integer, nullable=False),
    ForeignKeyConstraint(["tenant_id","space_id"], ["spaces.tenant_id","spaces.id"], ondelete="CASCADE"),
    Column("bucket", String(36), nullable=False, server_default="space"),
    UniqueConstraint("tenant_id","space_id","day","bucket"))
rate_windows = Table("rate_windows", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id")), Column("minute", timestamp),
    Column("used", Integer, nullable=False), PrimaryKeyConstraint("tenant_id", "minute"),
    CheckConstraint("used>=0", name="ck_tenant_minute_usage"))
Index("rate_windows_minute", rate_windows.c.minute)
Index("public_rate_windows_minute", public_rate_windows.c.minute)
gold_decisions = Table("gold_decisions", metadata,
    Column("receipt_id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, nullable=False), Column("space_id", uuid_type, nullable=False),
    Column("reference_id", String(64), nullable=False), Column("category", Text, nullable=False),
    Column("label", Text, nullable=False), Column("factors", json_type),
    Column("is_gold", Boolean, nullable=False, server_default=text("true")),
    Column("quality", Float, nullable=False, server_default=text("1")),
    Column("epoch", Integer, nullable=False, server_default=text("0")),
    Column("embedding", LargeBinary), Column("scored_at", timestamp, nullable=False),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"),
    UniqueConstraint("space_id", "reference_id"), CheckConstraint("is_gold AND quality=1"))
Index("gold_gate_window", gold_decisions.c.space_id, gold_decisions.c.category,
      gold_decisions.c.scored_at, gold_decisions.c.receipt_id)

decisions = Table("decisions", metadata,
    Column("task_id", uuid_type, ForeignKey("tasks.id"), index=True),
    Column("label_embedding", LargeBinary),
    Column("receipt_id", uuid_type, primary_key=True), Column("space_id", uuid_type, ForeignKey("spaces.id"), nullable=False),
    Column("tenant_id", uuid_type, nullable=False), Column("request_key", uuid_type, nullable=False),
    Column("request_hash", Text, nullable=False), Column("mac_key_version", Integer, nullable=False),
    Column("reference_id", String(64), nullable=False), Column("reference_tags", text_array, nullable=False),
    Column("category", Text, nullable=False), Column("factors", json_type),
    Column("entity_id", uuid_type),
    Column("entity_memory_id", Text),
    Column("agent_id", uuid_type),
    Column("partition_agent_id", uuid_type),
    Column("entity_snapshot", json_type),
    Column("entity_map_revision", BigInteger),
    Column("epoch", Integer, nullable=False, server_default=text("0")),
    Column("epoch_id", uuid_type),
    Column("tenant_zdr", Boolean, nullable=False), Column("action", Text, nullable=False),
    Column("cold_action", Text, nullable=False), Column("score_response", json_type, nullable=False),
    Column("revision", BigInteger, nullable=False), Column("scored_at", timestamp, nullable=False),
    Column("expertise_source", String(36)),
    ForeignKeyConstraint(["tenant_id", "tenant_zdr"], ["tenants.id", "tenants.zdr"], name="fk_decision_zdr"),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], name="fk_decision_space"),
    UniqueConstraint("space_id", "request_key", name="uq_decision_request"),
    UniqueConstraint("tenant_id", "receipt_id", name="uq_decision_scope"),
    CheckConstraint("length(reference_id)>0", name="ck_reference_nonempty"),
    CheckConstraint("cardinality(reference_tags)<=5 AND coalesce(array_ndims(reference_tags),1)=1 AND array_position(reference_tags,NULL) IS NULL", name="ck_reference_tags").ddl_if(dialect="postgresql"),
    CheckConstraint("json_type(reference_tags)='array' AND json_array_length(reference_tags)<=5", name="ck_reference_tags_sqlite").ddl_if(dialect="sqlite"),
    CheckConstraint("(tenant_zdr AND factors IS NULL) OR (NOT tenant_zdr AND factors IS NOT NULL AND jsonb_typeof(factors)='array')", name="ck_decision_factors").ddl_if(dialect="postgresql"),
    CheckConstraint("(tenant_zdr AND factors IS NULL) OR (NOT tenant_zdr AND factors IS NOT NULL)", name="ck_decision_factors_sqlite").ddl_if(dialect="sqlite"))
Index("ix_decisions_space_agent_created", decisions.c.space_id, decisions.c.agent_id, decisions.c.scored_at)
Index("decisions_memory_subject", decisions.c.space_id, decisions.c.entity_memory_id,
      sqlite_where=decisions.c.entity_memory_id.is_not(None), postgresql_where=decisions.c.entity_memory_id.is_not(None))
Index("decisions_page", decisions.c.space_id, decisions.c.scored_at, decisions.c.receipt_id)
Index("decisions_gate_window", decisions.c.space_id, decisions.c.category,
      decisions.c.scored_at.desc(), decisions.c.receipt_id.desc())

Index("decisions_expertise_subject", decisions.c.tenant_id, decisions.c.space_id, decisions.c.entity_id)

entity_memory = Table("entity_memory", metadata,
    Column("qualities", json_type, nullable=False, server_default=text("'[]'")),
    Column("resets", json_type, nullable=False, server_default=text("'[]'")),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("entity_id", Text, nullable=False),
    Column("count", Integer, nullable=False, server_default="0"),
    Column("sum_quality", Float, nullable=False, server_default="0.0"),
    Column("sum_quality_sq", Float, nullable=False, server_default="0.0"),
    Column("last_updated", timestamp, nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("space_id", "entity_id"))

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
    Column("expertise_graduated", Boolean, nullable=False, server_default=text("false")),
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
Index("edge_out_typed", entity_links.c.tenant_id, entity_links.c.source_entity_id, entity_links.c.link_type, entity_links.c.id)
Index("edge_in_typed", entity_links.c.tenant_id, entity_links.c.target_entity_id, entity_links.c.link_type, entity_links.c.id)
entity_dependencies = Table("entity_dependencies", metadata,
    Column("receipt_id", uuid_type, ForeignKey("decisions.receipt_id", ondelete="CASCADE"), primary_key=True),
    Column("edge_id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id"), nullable=False),
    Column("source_id", uuid_type, ForeignKey("entities.id"), nullable=False),
    Column("source_revision", BigInteger, nullable=False),
    Column("edge_revision", BigInteger, nullable=False))
Index("dependency_subject", entity_dependencies.c.tenant_id, entity_dependencies.c.source_id, entity_dependencies.c.receipt_id)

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
entity_dream_rules = Table("entity_dream_rules", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("rule_version", Integer, nullable=False), Column("name", Text, nullable=False),
    Column("rule_type", Text, nullable=False), Column("definition", json_type, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'active'")),
    Column("created_by", Text, nullable=False, server_default=text("'owner'")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("updated_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("space_id", "name", "rule_version", name="uq_dream_rule_version"),
    CheckConstraint("rule_type IN ('stale_field_decay','recompute')", name="ck_dream_rule_type"),
    CheckConstraint("status IN ('active','disabled')", name="ck_dream_rule_status"),
    CheckConstraint("rule_version>0", name="ck_dream_rule_version_positive"))
Index("dream_rules_space_status", entity_dream_rules.c.space_id, entity_dream_rules.c.status,
      entity_dream_rules.c.name, entity_dream_rules.c.rule_version)
entity_dream_schedules = Table("entity_dream_schedules", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("rule_id", uuid_type, ForeignKey("entity_dream_rules.id", ondelete="CASCADE"), nullable=False),
    Column("interval_seconds", Integer, nullable=False), Column("enabled", Boolean, nullable=False, server_default=text("false")),
    Column("next_run_at", timestamp), Column("last_scheduled_for", timestamp),
    Column("revision", BigInteger, nullable=False, server_default=text("1")),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("updated_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("space_id", "rule_id", name="uq_dream_schedule_rule"),
    CheckConstraint("interval_seconds>=60 AND interval_seconds<=604800", name="ck_dream_schedule_interval"),
    CheckConstraint("revision>0", name="ck_dream_schedule_revision"))
Index("dream_schedule_due", entity_dream_schedules.c.enabled, entity_dream_schedules.c.next_run_at,
      entity_dream_schedules.c.id)
entity_dream_runs = Table("entity_dream_runs", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("rule_id", uuid_type, ForeignKey("entity_dream_rules.id", ondelete="CASCADE"), nullable=False),
    Column("rule_version", Integer, nullable=False), Column("epoch", Integer, nullable=False),
    Column("trigger", Text, nullable=False), Column("scheduled_for", timestamp),
    Column("status", Text, nullable=False, server_default=text("'queued'")),
    Column("next_due_at", timestamp, nullable=False, server_default=func.now()),
    Column("cursor_entity_id", uuid_type), Column("lease_until", timestamp), Column("lease_token", Text),
    Column("worker_id", Text), Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("last_error", Text), Column("created_at", timestamp, nullable=False, server_default=func.now()),
    Column("updated_at", timestamp, nullable=False, server_default=func.now()), Column("completed_at", timestamp),
    UniqueConstraint("space_id", "id", name="uq_dream_run_space_id"),
    CheckConstraint("trigger IN ('manual','scheduled','catchup')", name="ck_dream_run_trigger"),
    CheckConstraint("status IN ('queued','running','completed','failed','cancelled','skipped')", name="ck_dream_run_status"),
    CheckConstraint("attempts>=0", name="ck_dream_run_attempts"))
Index("dream_runs_due", entity_dream_runs.c.status, entity_dream_runs.c.next_due_at,
      entity_dream_runs.c.tenant_id, entity_dream_runs.c.id)
Index("dream_runs_active_unique", entity_dream_runs.c.space_id, entity_dream_runs.c.epoch,
      entity_dream_runs.c.rule_version, unique=True,
      postgresql_where=entity_dream_runs.c.status.in_(("queued", "running")),
      sqlite_where=entity_dream_runs.c.status.in_(("queued", "running")))
entity_dream_items = Table("entity_dream_items", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("run_id", uuid_type, ForeignKey("entity_dream_runs.id", ondelete="CASCADE"), nullable=False),
    Column("entity_id", uuid_type, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False),
    Column("rule_version", Integer, nullable=False), Column("state", Text, nullable=False, server_default=text("'queued'")),
    Column("attempts", Integer, nullable=False, server_default=text("0")), Column("lease_until", timestamp),
    Column("lease_token", Text), Column("source_revision", BigInteger), Column("source_watermark", timestamp),
    Column("result", json_type), Column("error_code", Text), Column("updated_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("run_id", "entity_id", "rule_version", name="uq_dream_item_identity"),
    CheckConstraint("state IN ('queued','running','completed','failed','cancelled','skipped')", name="ck_dream_item_state"),
    CheckConstraint("attempts>=0", name="ck_dream_item_attempts"))
Index("dream_items_run_page", entity_dream_items.c.run_id, entity_dream_items.c.entity_id)
Index("dream_items_expired_lease", entity_dream_items.c.lease_until, entity_dream_items.c.id)
entity_dream_tenant_slots = Table("entity_dream_tenant_slots", metadata,
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
    Column("lease_until", timestamp), Column("lease_token", Text), Column("worker_id", Text),
    Column("last_served_at", timestamp), Column("updated_at", timestamp, nullable=False, server_default=func.now()))
Index("dream_tenant_slots_fairness", entity_dream_tenant_slots.c.last_served_at,
      entity_dream_tenant_slots.c.tenant_id)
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

graduation_ledger = Table("graduation_ledger", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("category_id", String(128), nullable=False),
    Column("previous_level", String(16), nullable=False),
    Column("new_level", String(16), nullable=False),
    Column("timestamp", timestamp, nullable=False, server_default=func.now()),
    Column("evidence_json", json_type, nullable=False),
    Column("trigger", String(32), nullable=False),
    Column("receipt_id", uuid_type, ForeignKey("decisions.receipt_id", ondelete="SET NULL")),
    CheckConstraint("previous_level IN ('SHADOW','PROPOSE','ACT')", name="ck_graduation_previous_level"),
    CheckConstraint("new_level IN ('SHADOW','PROPOSE','ACT')", name="ck_graduation_new_level"),
    CheckConstraint("trigger IN ('threshold_met','regime_shift','admin_override','requalification_passed','evidence_insufficient','transfer_applied')",
                    name="ck_graduation_trigger"),
    CheckConstraint("(previous_level <> new_level) OR trigger = 'transfer_applied'", name="ck_graduation_transition"))
Index("graduation_scope_page", graduation_ledger.c.tenant_id, graduation_ledger.c.space_id,
      graduation_ledger.c.timestamp, graduation_ledger.c.id)
Index("graduation_category_page", graduation_ledger.c.tenant_id, graduation_ledger.c.space_id,
      graduation_ledger.c.category_id, graduation_ledger.c.timestamp, graduation_ledger.c.id)

judgment_capital_configs = Table("judgment_capital_configs", metadata,
    Column("space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), primary_key=True),
    Column("tenant_id", uuid_type, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
    Column("cost_per_error", json_type, nullable=False),
    Column("replacement_cost_per_decision", Float, nullable=False, server_default=text("50")),
    Column("accuracy_without_learning", Float, nullable=False, server_default=text("0.55")),
    Column("decisions_per_year", Integer, nullable=False, server_default=text("2000")),
    Column("updated_at", timestamp, nullable=False, server_default=func.now()),
    CheckConstraint("replacement_cost_per_decision >= 0", name="ck_capital_replacement_cost"),
    CheckConstraint("accuracy_without_learning >= 0 AND accuracy_without_learning <= 1", name="ck_capital_baseline"),
    CheckConstraint("decisions_per_year >= 0", name="ck_capital_decisions_year"))
Index("capital_config_tenant", judgment_capital_configs.c.tenant_id, judgment_capital_configs.c.space_id)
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
    Column("paddle_cancel_at", timestamp), Column("paddle_schedule_seen_at", timestamp),
    Column("spend_cap_usd", Numeric(12, 2), server_default=text("50.00")),
    Column("spend_cap_alert_pct", Numeric(5, 4), nullable=False, server_default=text("0.80")),
    Column("allowed_cidrs", text_array),
    CheckConstraint("pending_plan IN ('free','starter','pro','business','enterprise')", name="ck_pending_plan"),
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
    Column("scans", BigInteger, nullable=False, server_default=text("0")),
    Column("unit_usd", Numeric(12, 8), nullable=False), PrimaryKeyConstraint("tenant_id", "month"),
    CheckConstraint("plan IN ('free','starter','pro','business','enterprise')", name="ck_usage_plan"),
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
    CheckConstraint("plan IN ('free','starter','pro','business','enterprise')", name="ck_meter_plan"),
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

decision_chains = Table("decision_chains", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", Text, nullable=False),
    Column("source_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("target_space_id", uuid_type, ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False),
    Column("factor_mapping", json_type, nullable=False),
    Column("propagation_mode", Text, nullable=False, server_default="on_verify"),
    Column("created_at", timestamp, nullable=False, server_default=func.now()),
    UniqueConstraint("source_space_id", "target_space_id", "tenant_id", name="uq_chain_pair"),
    CheckConstraint("source_space_id <> target_space_id", name="ck_chain_distinct"),
    CheckConstraint("propagation_mode = 'on_verify'", name="ck_chain_mode"))
Index("ix_chain_target", decision_chains.c.target_space_id)
chain_propagation_log = Table("chain_propagation_log", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", Text, nullable=False),
    # Keep the immutable chain identity and scope after the live FK is cleared.
    Column("original_chain_id", uuid_type, nullable=False),
    Column("chain_id", uuid_type, ForeignKey("decision_chains.id", ondelete="SET NULL")),
    Column("source_space_id", uuid_type, nullable=False),
    Column("target_space_id", uuid_type, nullable=False),
    Column("source_receipt_id", uuid_type, nullable=False),
    Column("factors_written", json_type, nullable=False),
    Column("status", Text, nullable=False),
    Column("error_detail", Text),
    Column("propagated_at", timestamp, nullable=False),
    CheckConstraint("status IN ('success','failed')", name="ck_chain_result"),
    UniqueConstraint("original_chain_id", "source_receipt_id", name="uq_chain_receipt"))
Index("ix_chain_history", chain_propagation_log.c.tenant_id, chain_propagation_log.c.source_space_id,
      chain_propagation_log.c.propagated_at)

extractor_registrations = Table("extractor_registrations", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, nullable=False), Column("space_id", uuid_type, nullable=False),
    Column("name", String(64), nullable=False), Column("config_json", json_type, nullable=False),
    Column("approved_spaces", json_type, nullable=False), Column("revision", Integer, nullable=False),
    Column("enabled", Boolean, nullable=False), Column("created_at", timestamp, nullable=False),
    Column("updated_at", timestamp, nullable=False),
    ForeignKeyConstraint(["tenant_id", "space_id"], ["spaces.tenant_id", "spaces.id"], ondelete="CASCADE"),
    UniqueConstraint("tenant_id", "name"), UniqueConstraint("tenant_id", "space_id", "id"))
extractor_credentials = Table("extractor_credentials", metadata,
    Column("id", uuid_type, primary_key=True),
    Column("tenant_id", uuid_type, nullable=False), Column("space_id", uuid_type, nullable=False),
    Column("registration_id", uuid_type, nullable=False, unique=True),
    Column("credential_ref", uuid_type, nullable=False), Column("destination_bound", Text, nullable=False),
    Column("encrypted_value", LargeBinary), Column("rotation_at", timestamp, nullable=False),
    Column("revoked_at", timestamp),
    ForeignKeyConstraint(["tenant_id", "space_id", "registration_id"],
        ["extractor_registrations.tenant_id", "extractor_registrations.space_id", "extractor_registrations.id"],
        ondelete="CASCADE"))
