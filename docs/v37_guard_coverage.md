# JM v3.7 guard coverage

All 109 returns and raises identified in the v3.7 sweep have direct test-call evidence. The two focused suites add 47 test functions and collect 58 cases across 48 production modules. The implementation and database schema are unchanged. [Original guard inventory](v37_coverage.md#unobserved-returns-and-raises-in-security-and-eligibility-checks)

| Verification | Result |
|---|---|
| Security suite | 24 passed |
| Eligibility suite | 34 passed, including separate memory and SQLite cases |
| Full hosted suite on isolated `62beb81`, with the two new files and `--fast --timeout=120` | **1,858 passed, 0 failed, 1 skipped** in 53m 08s. TB-1 passed 80/80. |
| Default-mode hosted qualification, reconciled by collected test ID | 1,858 passed, one delegated skip across the initial run and follow-up runs |
| Delegated root withdrawal-recovery suite | 5 passed |
| Mypy | Passed on both new files |

## What the tests establish

Each row below ties a production return or raise to a test that asserted the outcome. Where a denial can leave a side effect, tests also check the relevant state, such as the original credential binding, absence of a receipt or observation, empty rate buckets, uncharged capacity, or the queued job's lease. The zero-data-retention test drives the gate with real final observations, rejects a mismatched factor submission, then verifies that a correct retry writes exactly one observation.

Both new suites use local fixtures. The journal guard specific to PostgreSQL receives a simulated positive catalog result and must abort before provisioning. Its SQLite counterpart runs against a migrated product database. Connector, billing and external-extractor cases use controlled provider responses.

The default-mode run encountered a setup error in TB-1 F10. The disposable service logged a score request returning HTTP 503 after 171 seconds during this run. F10 passed on a fresh local database. The 120-second pytest timeout later stopped the process in the existing PostgreSQL privacy stress test. The continuation passed all 373 selected cases, including that stress test. Matching results to the collection by exact test ID accounts for all 1,859 cases. The hosted skip delegates withdrawal recovery to the five root tests above.

A repeat in the shared checkout overlapped unrelated schema edits, including migration 052. It reported 1,835 passes, three failures, 20 errors and one skip. PostgreSQL rejected the new entity-memory foreign key during fixture setup. The release result above comes from a detached checkout of the sweep commit with byte-identical copies of the two new test files. That checkout also independently reproduced all 109 guard hits.

## Measurement

Run the following from the repository root with a temporary coverage configuration containing the settings below. SQLAlchemy switches greenlets across awaits, so tracing both threads and greenlets matters for the durable branches.

```ini
[run]
branch = True
concurrency = thread,greenlet
```

```shell
python -m pytest hosted/tests/test_security_coverage.py hosted/tests/test_eligibility_coverage.py -v --cov=jm_hosted --cov-config=guard-coverage.ini --cov-branch --cov-context=test --cov-report=
python -m coverage json --show-contexts -o guard-coverage.json
```

Only the named test's pytest call context counts. For each inventory row, the trace enters the guarded body and executes the listed exit. For inline raises, the trace unwinds to the surrounding context manager. Parameterized cases share a function link. The denominator is the 109 enumerated exits, not every path through the hosted application.

## Branch-to-test evidence

| Production exit | Function | Focused test |
|---|---|---|
| [agents/router.py:63](../hosted/jm_hosted/agents/router.py#L63) | `_owner` | [`test_agent_scoring_does_not_confer_write_or_review`](../hosted/tests/test_security_coverage.py#L65) |
| [agents/storage.py:57](../hosted/jm_hosted/agents/storage.py#L57) | `register` | [`test_agent_capacity_preserves_existing_registry`](../hosted/tests/test_security_coverage.py#L43) |
| [agents/storage.py:119](../hosted/jm_hosted/agents/storage.py#L119) | `bind_key` | [`test_agent_credential_binding_is_scoped_and_immutable`](../hosted/tests/test_security_coverage.py#L52) |
| [agents/storage.py:124](../hosted/jm_hosted/agents/storage.py#L124) | `bind_key` | [`test_agent_credential_binding_is_scoped_and_immutable`](../hosted/tests/test_security_coverage.py#L52) |
| [agents/storage.py:127](../hosted/jm_hosted/agents/storage.py#L127) | `bind_key` | [`test_agent_credential_binding_is_scoped_and_immutable`](../hosted/tests/test_security_coverage.py#L52) |
| [agents/storage.py:183](../hosted/jm_hosted/agents/storage.py#L183) | `authorize` | [`test_agent_scoring_does_not_confer_write_or_review`](../hosted/tests/test_security_coverage.py#L65) |
| [agents/storage.py:325](../hosted/jm_hosted/agents/storage.py#L325) | `verify` | [`test_agent_scoring_does_not_confer_write_or_review`](../hosted/tests/test_security_coverage.py#L65) |
| [agents/storage.py:329](../hosted/jm_hosted/agents/storage.py#L329) | `verify` | [`test_agent_scoring_does_not_confer_write_or_review`](../hosted/tests/test_security_coverage.py#L65) |
| [agents/storage.py:391](../hosted/jm_hosted/agents/storage.py#L391) | `gate` | [`test_agent_scoring_does_not_confer_write_or_review`](../hosted/tests/test_security_coverage.py#L65) |
| [billing/paddle.py:258](../hosted/jm_hosted/billing/paddle.py#L258) | `process_event` | [`test_billing_event_for_different_customer_has_no_effect`](../hosted/tests/test_security_coverage.py#L313) |
| [connectors/google_calendar.py:93](../hosted/jm_hosted/connectors/google_calendar.py#L93) | `_select_mode` | [`test_google_missing_credentials_or_refresh_token_response`](../hosted/tests/test_security_coverage.py#L155) |
| [connectors/google_calendar.py:176](../hosted/jm_hosted/connectors/google_calendar.py#L176) | `_poll_live` | [`test_google_expired_sync_cursor_restarts_once`](../hosted/tests/test_security_coverage.py#L170) |
| [connectors/google_calendar.py:235](../hosted/jm_hosted/connectors/google_calendar.py#L235) | `_refresh_access_token` | [`test_google_missing_credentials_or_refresh_token_response`](../hosted/tests/test_security_coverage.py#L155) |
| [connectors/slack.py:208](../hosted/jm_hosted/connectors/slack.py#L208) | `_request_json` | [`test_slack_revoked_bot_is_terminal`](../hosted/tests/test_security_coverage.py#L181) |
| [conservation/actor_api.py:28](../hosted/jm_hosted/conservation/actor_api.py#L28) | `context` | [`test_agent_registration_requires_feature_scope_and_retention`](../hosted/tests/test_security_coverage.py#L86) |
| [conservation/actor_api.py:58](../hosted/jm_hosted/conservation/actor_api.py#L58) | `validate` | [`test_agent_registration_requires_feature_scope_and_retention`](../hosted/tests/test_security_coverage.py#L86) |
| [conservation/actor_api.py:88](../hosted/jm_hosted/conservation/actor_api.py#L88) | `register` | [`test_agent_registration_requires_feature_scope_and_retention`](../hosted/tests/test_security_coverage.py#L86) |
| [conservation/actor_api.py:200](../hosted/jm_hosted/conservation/actor_api.py#L200) | `bind` | [`test_actor_binding_checks_role_category_and_reassignment`](../hosted/tests/test_security_coverage.py#L103) |
| [conservation/actor_api.py:204](../hosted/jm_hosted/conservation/actor_api.py#L204) | `bind` | [`test_actor_binding_checks_role_category_and_reassignment`](../hosted/tests/test_security_coverage.py#L103) |
| [conservation/actor_api.py:244](../hosted/jm_hosted/conservation/actor_api.py#L244) | `readable` | [`test_actor_binding_checks_role_category_and_reassignment`](../hosted/tests/test_security_coverage.py#L103) |
| [conservation/api.py:75](../hosted/jm_hosted/conservation/api.py#L75) | `grant_owner` | [`test_conservation_grants_recheck_both_live_owner_keys`](../hosted/tests/test_security_coverage.py#L137) |
| [conservation/api.py:84](../hosted/jm_hosted/conservation/api.py#L84) | `grant_owner` | [`test_conservation_grants_recheck_both_live_owner_keys`](../hosted/tests/test_security_coverage.py#L137) |
| [conservation/api.py:93](../hosted/jm_hosted/conservation/api.py#L93) | `grant_owner` | [`test_conservation_grants_recheck_both_live_owner_keys`](../hosted/tests/test_security_coverage.py#L137) |
| [conservation/api.py:113](../hosted/jm_hosted/conservation/api.py#L113) | `configure` | [`test_conservation_grants_recheck_both_live_owner_keys`](../hosted/tests/test_security_coverage.py#L137) |
| [conservation/budget.py:54](../hosted/jm_hosted/conservation/budget.py#L54) | `locked` | [`test_conservation_grants_recheck_both_live_owner_keys`](../hosted/tests/test_security_coverage.py#L137) |
| [conservation/integration.py:59](../hosted/jm_hosted/conservation/integration.py#L59) | `final` | [`test_conservation_declines_unconfigured_propagation`](../hosted/tests/test_eligibility_coverage.py#L201) |
| [conservation/integration.py:197](../hosted/jm_hosted/conservation/integration.py#L197) | `maintenance` | [`test_conservation_declines_unconfigured_propagation`](../hosted/tests/test_eligibility_coverage.py#L201) |
| [conservation/partitions.py:115](../hosted/jm_hosted/conservation/partitions.py#L115) | `actor` | [`test_actor_binding_checks_role_category_and_reassignment`](../hosted/tests/test_security_coverage.py#L103) |
| [conservation/partitions.py:128](../hosted/jm_hosted/conservation/partitions.py#L128) | `actor` | [`test_actor_binding_checks_role_category_and_reassignment`](../hosted/tests/test_security_coverage.py#L103) |
| [conservation/partitions.py:139](../hosted/jm_hosted/conservation/partitions.py#L139) | `check_inputs` | [`test_restricted_agent_cannot_read_raw_or_linked_fields`](../hosted/tests/test_security_coverage.py#L328) |
| [conservation/partitions.py:175](../hosted/jm_hosted/conservation/partitions.py#L175) | `check_inputs` | [`test_restricted_agent_cannot_read_raw_or_linked_fields`](../hosted/tests/test_security_coverage.py#L328) |
| [logging_handler.py:25](../hosted/jm_hosted/logging_handler.py#L25) | `__init__` | [`test_operational_log_bounds_and_scoped_views`](../hosted/tests/test_security_coverage.py#L191) |
| [middleware/fence.py:44](../hosted/jm_hosted/middleware/fence.py#L44) | `_check` | [`test_fence_stops_retired_subject_and_passes_public_db_request`](../hosted/tests/test_security_coverage.py#L218) |
| [middleware/fence.py:55](../hosted/jm_hosted/middleware/fence.py#L55) | `_check` | [`test_fence_stops_retired_subject_and_passes_public_db_request`](../hosted/tests/test_security_coverage.py#L218) |
| [middleware/request_log.py:48](../hosted/jm_hosted/middleware/request_log.py#L48) | `recent` | [`test_operational_log_bounds_and_scoped_views`](../hosted/tests/test_security_coverage.py#L191) |
| [policy.py:104](../hosted/jm_hosted/policy.py#L104) | `confirm_route` | [`test_score_rechecks_selected_policy_and_erasure`](../hosted/tests/test_eligibility_coverage.py#L108) |
| [policy.py:107](../hosted/jm_hosted/policy.py#L107) | `confirm_route` | [`test_score_rechecks_selected_policy_and_erasure`](../hosted/tests/test_eligibility_coverage.py#L108) |
| [propagation/router.py:34](../hosted/jm_hosted/propagation/router.py#L34) | `install` | [`test_propagation_routes_and_worker_refuse_missing_space`](../hosted/tests/test_eligibility_coverage.py#L159) |
| [propagation/router.py:125](../hosted/jm_hosted/propagation/router.py#L125) | `listing` | [`test_propagation_routes_and_worker_refuse_missing_space`](../hosted/tests/test_eligibility_coverage.py#L159) |
| [propagation/router.py:197](../hosted/jm_hosted/propagation/router.py#L197) | `retire` | [`test_propagation_routes_and_worker_refuse_missing_space`](../hosted/tests/test_eligibility_coverage.py#L159) |
| [propagation/rules.py:36](../hosted/jm_hosted/propagation/rules.py#L36) | `unpack_rule_config` | [`test_duplicate_rule_options_do_not_override_owner_definition`](../hosted/tests/test_eligibility_coverage.py#L212) |
| [propagation/worker.py:47](../hosted/jm_hosted/propagation/worker.py#L47) | `claim` | [`test_worker_fences_deferred_claim_and_lost_slot`](../hosted/tests/test_eligibility_coverage.py#L178) |
| [propagation/worker.py:82](../hosted/jm_hosted/propagation/worker.py#L82) | `process` | [`test_propagation_routes_and_worker_refuse_missing_space`](../hosted/tests/test_eligibility_coverage.py#L159) |
| [propagation/worker.py:107](../hosted/jm_hosted/propagation/worker.py#L107) | `process` | [`test_worker_fences_deferred_claim_and_lost_slot`](../hosted/tests/test_eligibility_coverage.py#L178) |
| [routers/admin.py:248](../hosted/jm_hosted/routers/admin.py#L248) | `revoke_key` | [`test_key_revocation_and_activation_recheck_live_binding`](../hosted/tests/test_security_coverage.py#L247) |
| [routers/admin.py:402](../hosted/jm_hosted/routers/admin.py#L402) | `checkout` | [`test_checkout_approval_withdrawn_during_provider_call`](../hosted/tests/test_security_coverage.py#L297) |
| [routers/auth.py:68](../hosted/jm_hosted/routers/auth.py#L68) | `register` | [`test_superseded_registration_cannot_issue_usable_key`](../hosted/tests/test_security_coverage.py#L257) |
| [routers/auth.py:111](../hosted/jm_hosted/routers/auth.py#L111) | `confirm_recovery` | [`test_recovery_refuses_missing_wrong_and_erased_tokens`](../hosted/tests/test_security_coverage.py#L268) |
| [routers/auth.py:116](../hosted/jm_hosted/routers/auth.py#L116) | `confirm_recovery` | [`test_recovery_refuses_missing_wrong_and_erased_tokens`](../hosted/tests/test_security_coverage.py#L268) |
| [routers/auth.py:119](../hosted/jm_hosted/routers/auth.py#L119) | `confirm_recovery` | [`test_recovery_refuses_missing_wrong_and_erased_tokens`](../hosted/tests/test_security_coverage.py#L268) |
| [routers/billing.py:59](../hosted/jm_hosted/routers/billing.py#L59) | `events` | [`test_billing_rejects_unsigned_event_before_processing`](../hosted/tests/test_security_coverage.py#L285) |
| [routers/brain.py:79](../hosted/jm_hosted/routers/brain.py#L79) | `_reader` | [`test_actor_binding_checks_role_category_and_reassignment`](../hosted/tests/test_security_coverage.py#L103) |
| [routers/chains.py:102](../hosted/jm_hosted/routers/chains.py#L102) | `config` | [`test_chain_target_reads_scoped_config_and_zdr_refuses_link`](../hosted/tests/test_eligibility_coverage.py#L146) |
| [routers/chains.py:135](../hosted/jm_hosted/routers/chains.py#L135) | `create_chain` | [`test_chain_target_reads_scoped_config_and_zdr_refuses_link`](../hosted/tests/test_eligibility_coverage.py#L146) |
| [routers/cohorts.py:116](../hosted/jm_hosted/routers/cohorts.py#L116) | `history` | [`test_unknown_space_reads_return_scoped_absence`](../hosted/tests/test_eligibility_coverage.py#L33) |
| [routers/cohorts.py:142](../hosted/jm_hosted/routers/cohorts.py#L142) | `history` | [`test_unknown_space_reads_return_scoped_absence`](../hosted/tests/test_eligibility_coverage.py#L33) |
| [routers/counterfactual.py:46](../hosted/jm_hosted/routers/counterfactual.py#L46) | `_enforce_rate_limit` | [`test_rate_exemption_leaves_all_three_buckets_empty`](../hosted/tests/test_security_coverage.py#L204) |
| [routers/dashboard.py:85](../hosted/jm_hosted/routers/dashboard.py#L85) | `_forced_closed` | [`test_regime_override_is_category_scoped`](../hosted/tests/test_eligibility_coverage.py#L137) |
| [routers/entities.py:61](../hosted/jm_hosted/routers/entities.py#L61) | `_allow_persistent` | [`test_disabled_features_do_not_disclose_entity_or_demand`](../hosted/tests/test_eligibility_coverage.py#L82) |
| [routers/entities.py:177](../hosted/jm_hosted/routers/entities.py#L177) | `_reserve_memory_write` | [`test_rate_exemption_leaves_all_three_buckets_empty`](../hosted/tests/test_security_coverage.py#L204) |
| [routers/entities.py:279](../hosted/jm_hosted/routers/entities.py#L279) | `create_entity` | [`test_external_entity_key_cannot_be_reassigned`](../hosted/tests/test_eligibility_coverage.py#L71) |
| [routers/entities.py:395](../hosted/jm_hosted/routers/entities.py#L395) | `list_timeline` | [`test_unknown_entity_cannot_read_links_or_attach_config`](../hosted/tests/test_eligibility_coverage.py#L55) |
| [routers/entities.py:448](../hosted/jm_hosted/routers/entities.py#L448) | `list_links` | [`test_unknown_entity_cannot_read_links_or_attach_config`](../hosted/tests/test_eligibility_coverage.py#L55) |
| [routers/entities.py:466](../hosted/jm_hosted/routers/entities.py#L466) | `page_links` | [`test_unknown_entity_cannot_read_links_or_attach_config`](../hosted/tests/test_eligibility_coverage.py#L55) |
| [routers/entities.py:472](../hosted/jm_hosted/routers/entities.py#L472) | `page_links` | [`test_unknown_entity_cannot_read_links_or_attach_config`](../hosted/tests/test_eligibility_coverage.py#L55) |
| [routers/entities.py:506](../hosted/jm_hosted/routers/entities.py#L506) | `create_config` | [`test_unknown_entity_cannot_read_links_or_attach_config`](../hosted/tests/test_eligibility_coverage.py#L55) |
| [routers/entities.py:514](../hosted/jm_hosted/routers/entities.py#L514) | `create_config` | [`test_unknown_entity_cannot_read_links_or_attach_config`](../hosted/tests/test_eligibility_coverage.py#L55) |
| [routers/entity_dream.py:128](../hosted/jm_hosted/routers/entity_dream.py#L128) | `start_run` | [`test_dream_work_must_reference_existing_rule_and_schedule`](../hosted/tests/test_eligibility_coverage.py#L96) |
| [routers/entity_dream.py:181](../hosted/jm_hosted/routers/entity_dream.py#L181) | `set_schedule` | [`test_dream_work_must_reference_existing_rule_and_schedule`](../hosted/tests/test_eligibility_coverage.py#L96) |
| [routers/entity_dream.py:225](../hosted/jm_hosted/routers/entity_dream.py#L225) | `toggle_schedule` | [`test_dream_work_must_reference_existing_rule_and_schedule`](../hosted/tests/test_eligibility_coverage.py#L96) |
| [routers/entity_importance.py:122](../hosted/jm_hosted/routers/entity_importance.py#L122) | `get_importance` | [`test_disabled_features_do_not_disclose_entity_or_demand`](../hosted/tests/test_eligibility_coverage.py#L82) |
| [routers/events.py:53](../hosted/jm_hosted/routers/events.py#L53) | `_enforce_rate_limit` | [`test_rate_exemption_leaves_all_three_buckets_empty`](../hosted/tests/test_security_coverage.py#L204) |
| [routers/expertise_policy.py:30](../hosted/jm_hosted/routers/expertise_policy.py#L30) | `access` | [`test_disabled_features_do_not_disclose_entity_or_demand`](../hosted/tests/test_eligibility_coverage.py#L82) |
| [routers/expertise_scan.py:132](../hosted/jm_hosted/routers/expertise_scan.py#L132) | `resolve_adapter` | [`test_registry_scopes_lookup_binding_and_uncached_health`](../hosted/tests/test_eligibility_coverage.py#L249) |
| [routers/expertise_scan.py:226](../hosted/jm_hosted/routers/expertise_scan.py#L226) | `prepare_preview` | [`test_changed_calibration_aborts_preview`](../hosted/tests/test_eligibility_coverage.py#L272) |
| [routers/expertise_scan.py:311](../hosted/jm_hosted/routers/expertise_scan.py#L311) | `authorize_dispatch` | [`test_revoked_calibration_before_dispatch_prevents_external_charge`](../hosted/tests/test_eligibility_coverage.py#L287) |
| [routers/expertise_scan.py:327](../hosted/jm_hosted/routers/expertise_scan.py#L327) | `scan` | [`test_changed_calibration_aborts_preview`](../hosted/tests/test_eligibility_coverage.py#L272) |
| [routers/feedback.py:338](../hosted/jm_hosted/routers/feedback.py#L338) | `feedback_history` | [`test_unknown_space_reads_return_scoped_absence`](../hosted/tests/test_eligibility_coverage.py#L33) |
| [routers/jev.py:48](../hosted/jm_hosted/routers/jev.py#L48) | `_jev` | [`test_unknown_space_reads_return_scoped_absence`](../hosted/tests/test_eligibility_coverage.py#L33) |
| [routers/score.py:66](../hosted/jm_hosted/routers/score.py#L66) | `issue_score` | [`test_score_rechecks_selected_policy_and_erasure`](../hosted/tests/test_eligibility_coverage.py#L108) |
| [routers/temporal.py:84](../hosted/jm_hosted/routers/temporal.py#L84) | `timeline` | [`test_unknown_space_reads_return_scoped_absence`](../hosted/tests/test_eligibility_coverage.py#L33) |
| [routers/temporal.py:113](../hosted/jm_hosted/routers/temporal.py#L113) | `entity_validity` | [`test_unknown_entity_cannot_read_links_or_attach_config`](../hosted/tests/test_eligibility_coverage.py#L55) |
| [routers/temporal.py:163](../hosted/jm_hosted/routers/temporal.py#L163) | `space_diff` | [`test_unknown_space_reads_return_scoped_absence`](../hosted/tests/test_eligibility_coverage.py#L33) |
| [routers/verify.py:53](../hosted/jm_hosted/routers/verify.py#L53) | `verify` | [`test_pending_verify_rejects_absent_and_corrected_receipts`](../hosted/tests/test_eligibility_coverage.py#L379) |
| [routers/verify.py:79](../hosted/jm_hosted/routers/verify.py#L79) | `verify` | [`test_pending_verify_rejects_absent_and_corrected_receipts`](../hosted/tests/test_eligibility_coverage.py#L379) |
| [routers/webhooks.py:79](../hosted/jm_hosted/routers/webhooks.py#L79) | `_reserve_hook` | [`test_unknown_space_reads_return_scoped_absence`](../hosted/tests/test_eligibility_coverage.py#L33) |
| [safety/audit.py:70](../hosted/jm_hosted/safety/audit.py#L70) | `append` | [`test_missing_tenant_has_no_audit_or_legacy_seal`](../hosted/tests/test_security_coverage.py#L234) |
| [safety/zdr.py:44](../hosted/jm_hosted/safety/zdr.py#L44) | `compute_commitment` | [`test_invalid_commitment_material_is_rejected_before_use`](../hosted/tests/test_security_coverage.py#L376) |
| [scoring/oracle.py:53](../hosted/jm_hosted/scoring/oracle.py#L53) | `adjudicate` | [`test_evidence_for_another_case_cannot_adjudicate`](../hosted/tests/test_security_coverage.py#L384) |
| [storage/entity_erasure.py:104](../hosted/jm_hosted/storage/entity_erasure.py#L104) | `erase_db` | [`test_retry_after_entity_erasure_uses_persistent_journal`](../hosted/tests/test_eligibility_coverage.py#L309) |
| [storage/entity_snapshot.py:92](../hosted/jm_hosted/storage/entity_snapshot.py#L92) | `build_snapshot` | [`test_linked_snapshot_requires_live_peer_in_same_space`](../hosted/tests/test_eligibility_coverage.py#L127) |
| [storage/erasure.py:139](../hosted/jm_hosted/storage/erasure.py#L139) | `initialize` | [`test_postgres_catalog_positive_prevents_journal_provisioning`](../hosted/tests/test_security_coverage.py#L352) |
| [storage/erasure.py:143](../hosted/jm_hosted/storage/erasure.py#L143) | `initialize` | [`test_journal_rejects_catalog_with_product_tables`](../hosted/tests/test_security_coverage.py#L340) |
| [storage/expertise_intake.py:253](../hosted/jm_hosted/storage/expertise_intake.py#L253) | `context` | [`test_intake_rechecks_issuer_custody_and_erasure`](../hosted/tests/test_eligibility_coverage.py#L219) |
| [storage/expertise_intake.py:277](../hosted/jm_hosted/storage/expertise_intake.py#L277) | `context` | [`test_intake_rechecks_issuer_custody_and_erasure`](../hosted/tests/test_eligibility_coverage.py#L219) |
| [storage/expertise_intake.py:282](../hosted/jm_hosted/storage/expertise_intake.py#L282) | `context` | [`test_intake_rechecks_issuer_custody_and_erasure`](../hosted/tests/test_eligibility_coverage.py#L219) |
| [storage/expertise_intake.py:286](../hosted/jm_hosted/storage/expertise_intake.py#L286) | `context` | [`test_intake_rechecks_issuer_custody_and_erasure`](../hosted/tests/test_eligibility_coverage.py#L219) |
| [storage/extractor_registry.py:86](../hosted/jm_hosted/storage/extractor_registry.py#L86) | `authorize` | [`test_registry_scopes_lookup_binding_and_uncached_health`](../hosted/tests/test_eligibility_coverage.py#L249) |
| [storage/extractor_registry.py:113](../hosted/jm_hosted/storage/extractor_registry.py#L113) | `get` | [`test_registration_consent_and_tenant_name_scope`](../hosted/tests/test_eligibility_coverage.py#L349) / [`test_registry_scopes_lookup_binding_and_uncached_health`](../hosted/tests/test_eligibility_coverage.py#L249) |
| [storage/extractor_registry.py:168](../hosted/jm_hosted/storage/extractor_registry.py#L168) | `register` | [`test_registration_consent_and_tenant_name_scope`](../hosted/tests/test_eligibility_coverage.py#L349) |
| [storage/extractor_registry.py:181](../hosted/jm_hosted/storage/extractor_registry.py#L181) | `register` | [`test_registration_consent_and_tenant_name_scope`](../hosted/tests/test_eligibility_coverage.py#L349) |
| [storage/extractor_registry.py:310](../hosted/jm_hosted/storage/extractor_registry.py#L310) | `cached_health` | [`test_registry_scopes_lookup_binding_and_uncached_health`](../hosted/tests/test_eligibility_coverage.py#L249) |
| [storage/flows.py:492](../hosted/jm_hosted/storage/flows.py#L492) | `score` | [`test_score_rechecks_tenant_actor_and_zdr_entity`](../hosted/tests/test_eligibility_coverage.py#L321) |
| [storage/flows.py:508](../hosted/jm_hosted/storage/flows.py#L508) | `score` | [`test_score_rechecks_tenant_actor_and_zdr_entity`](../hosted/tests/test_eligibility_coverage.py#L321) |
| [storage/flows.py:518](../hosted/jm_hosted/storage/flows.py#L518) | `score` | [`test_score_rechecks_tenant_actor_and_zdr_entity`](../hosted/tests/test_eligibility_coverage.py#L321) |
| [storage/flows.py:634](../hosted/jm_hosted/storage/flows.py#L634) | `score` | [`test_inflight_chain_change_cancels_score`](../hosted/tests/test_eligibility_coverage.py#L336) |
| [storage/flows.py:849](../hosted/jm_hosted/storage/flows.py#L849) | `verify` | [`test_zdr_rejected_learning_preserves_observation_count`](../hosted/tests/test_eligibility_coverage.py#L399) |
| [storage/postgres.py:232](../hosted/jm_hosted/storage/postgres.py#L232) | `activate_registration` | [`test_key_revocation_and_activation_recheck_live_binding`](../hosted/tests/test_security_coverage.py#L247) |
| [storage/seal_legacy.py:19](../hosted/jm_hosted/storage/seal_legacy.py#L19) | `seal_legacy` | [`test_missing_tenant_has_no_audit_or_legacy_seal`](../hosted/tests/test_security_coverage.py#L234) |
