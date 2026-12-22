# v3.7 measured coverage

Python entry counts include concrete, named public functions and methods with a function-entry arc during a pytest call. Import, setup, teardown and separate service processes are excluded. Line numbers identify explicit raises and first exception-handler statements without a call-phase hit. A hit establishes execution. The individual test assertions determine the behavior covered.

| Application module under hosted/jm_hosted | Entered / total | New cases entering module | Unobserved public functions | Unobserved raise / recovery lines |
|---|---:|---:|---|---|
| __init__.py | 0/0 | 0 | — | — / — |
| _typing.py | 0/0 | 0 | — | — / — |
| agents/__init__.py | 0/0 | 0 | — | — / — |
| agents/models.py | 0/1 | 0 | Principal.is_global | — / — |
| agents/router.py | 0/6 | 0 | create_agent, list_agents, patch_agent, bind_credential, agent_importance, agent_gate | 52, 63, 76, 88, 109, 111, 125, 147, 162 / 76, 88, 109, 111, 125, 147, 162 |
| agents/security.py | 4/4 | 0 | — | — / — |
| agents/storage.py | 14/14 | 0 | — | 46, 52, 55, 57, 75, 77, 80, 119, 122, 124, 127, 140, 158, 161, 175, 183, 189, 191, 199, 271, 274, 284, 295, 325, 329, 331, 391, 396 / — |
| auth.py | 5/5 | 57 | — | — / — |
| billing/__init__.py | 0/0 | 0 | — | — / — |
| billing/metering.py | 3/4 | 32 | at_limit | 107 / — |
| billing/paddle.py | 7/11 | 0 | PaddleGateway.client, PaddleGateway.create_customer, PaddleGateway.cancel_checkout, PaddleGateway.portal | 118, 133, 147, 156, 160, 168 / 51, 155 |
| billing/tiers.py | 4/4 | 16 | — | 32, 48 / — |
| brain.py | 4/4 | 0 | — | 81, 96 / — |
| brain_engine.py | 5/5 | 3 | — | — / 98, 194 |
| brain_scans.py | 4/4 | 1 | — | 40, 58, 60, 71, 83, 88, 138, 150, 179, 198, 245 / — |
| common/__init__.py | 0/0 | 0 | — | — / — |
| common/pii_validator.py | 2/2 | 28 | — | — / — |
| config.py | 3/3 | 9 | — | 103 / 85, 90 |
| connectors/__init__.py | 0/0 | 0 | — | — / — |
| connectors/base.py | 2/2 | 1 | — | — / — |
| connectors/google_calendar.py | 3/3 | 0 | — | 46, 81, 91, 93, 109, 113, 121, 125, 165, 191, 199, 206, 213, 215, 231, 235, 274, 317, 322 / 113, 125, 204, 322 |
| connectors/google_calendar_fixtures.py | 1/1 | 0 | — | — / — |
| connectors/hubspot.py | 4/4 | 1 | — | 48, 54, 135, 212, 220, 226, 232, 235, 237 / 133, 224 |
| connectors/resolution.py | 15/15 | 1 | — | 85, 87, 104, 284, 288, 303 / — |
| connectors/slack.py | 5/5 | 1 | — | 64, 103, 151, 187, 190, 196, 200, 203, 208, 211, 213, 218 / 101, 345, 352 |
| connectors/slack_fixtures.py | 1/1 | 0 | — | — / — |
| connectors/worker.py | 9/10 | 1 | ConnectorWorker.run_forever | 66, 68 / — |
| conservation/__init__.py | 0/0 | 0 | — | — / — |
| conservation/actor_api.py | 10/10 | 1 | — | 28, 45, 58, 78, 86, 88, 143, 145, 151, 184, 188, 200, 204, 244 / 188 |
| conservation/api.py | 7/7 | 0 | — | 57, 69, 75, 84, 93, 113, 133, 136, 287, 293 / 293 |
| conservation/budget.py | 10/10 | 5 | — | 34, 54, 363 / — |
| conservation/integration.py | 7/7 | 3 | — | 26, 39, 152 / — |
| conservation/partitions.py | 5/5 | 6 | — | 105, 115, 128, 139, 160, 175, 189, 198, 210, 223, 253, 264, 298 / 264 |
| conservation/schema.py | 4/4 | 0 | — | — / — |
| contracts.py | 3/3 | 37 | — | — / — |
| db/__init__.py | 0/0 | 0 | — | — / — |
| db/migrate.py | 2/2 | 0 | — | 62 / — |
| db/models.py | 0/0 | 0 | — | — / — |
| dream/__init__.py | 0/0 | 0 | — | — / — |
| dream/enrichment.py | 5/5 | 0 | — | 81, 83, 233 / 190, 307, 394, 417, 420 |
| dream/scheduler.py | 5/6 | 0 | DreamScheduler.notify_events | 22 / — |
| email.py | 2/3 | 0 | send_email | — / 22 |
| entities/__init__.py | 0/0 | 0 | — | — / — |
| entities/contracts.py | 1/1 | 0 | — | 32 / — |
| entities/entity_models.py | 2/3 | 8 | state_digest | 17, 23, 28, 33, 40, 43, 47, 52 / 52 |
| entities/relationships.py | 5/5 | 13 | — | 67, 72, 91 / — |
| events/__init__.py | 3/3 | 0 | — | 37, 107, 110, 120, 128, 138 / 62 |
| events/inbox.py | 8/9 | 0 | due_tenants | 70, 75 / — |
| expertise.py | 9/9 | 23 | — | 211 / — |
| feedback/__init__.py | 0/0 | 0 | — | — / — |
| feedback/contracts.py | 0/0 | 0 | — | — / — |
| feedback/engine.py | 16/16 | 5 | — | 99, 108, 125, 129, 131, 283 / — |
| feedback/reviews.py | 7/7 | 0 | — | — / — |
| logging_handler.py | 3/3 | 0 | — | 25 / 66, 128 |
| main.py | 1/1 | 57 | — | — / — |
| mcp_server.py | 5/6 | 0 | main | 24 / 43, 47, 102, 125 |
| mcp_tools.py | 1/1 | 1 | — | — / — |
| middleware/__init__.py | 0/0 | 0 | — | — / — |
| middleware/auth.py | 4/4 | 57 | — | — / 150, 167 |
| middleware/body.py | 1/1 | 22 | — | 20, 25 / — |
| middleware/errors.py | 5/6 | 42 | score_limit_response | — / — |
| middleware/fence.py | 1/1 | 52 | — | — / 22, 78 |
| middleware/request_log.py | 5/5 | 57 | — | 36 / — |
| models.py | 3/3 | 28 | — | — / — |
| policy.py | 11/11 | 25 | — | 48, 104, 107, 118 / — |
| propagation/__init__.py | 0/0 | 0 | — | — / — |
| propagation/engine.py | 11/11 | 0 | — | 195, 444, 511 / — |
| propagation/router.py | 2/2 | 2 | — | 34, 57, 66, 125, 136, 197, 200 / 136 |
| propagation/rules.py | 4/4 | 0 | — | 36, 43, 48, 50, 53, 55 / — |
| propagation/schema_027.py | 1/1 | 0 | — | — / — |
| propagation/worker.py | 3/3 | 0 | — | 73, 82, 107, 120 / — |
| purge.py | 5/5 | 0 | — | 152 / 51 |
| regime/__init__.py | 0/0 | 0 | — | — / — |
| regime/detector.py | 6/9 | 2 | RegimeDetector.set_baseline, RegimeDetector.detect_source_change, RegimeDetector.observations | — / — |
| regime/integration.py | 1/1 | 0 | — | — / — |
| regime/qualification.py | 8/8 | 13 | — | — / — |
| rotate_keys.py | 1/2 | 0 | main | 44, 49 / — |
| routers/__init__.py | 0/0 | 0 | — | — / — |
| routers/admin.py | 14/14 | 13 | — | 60, 104, 106, 108, 112, 142, 198, 248, 286, 296, 306, 311, 319, 356, 360, 366, 391, 398, 402 / 104, 112, 142, 306, 311, 366 |
| routers/auth.py | 4/4 | 0 | — | 50, 68, 111, 116, 119 / — |
| routers/billing.py | 1/1 | 0 | — | 21, 24, 37, 44, 59, 67, 70 / 70 |
| routers/brain.py | 3/3 | 0 | — | 59, 71, 76, 79, 81 / — |
| routers/chains.py | 9/9 | 0 | — | 104, 135 / — |
| routers/cohorts.py | 5/5 | 0 | — | 116, 142 / — |
| routers/compat.py | 1/1 | 0 | — | 23, 28 / — |
| routers/connectors.py | 14/14 | 1 | — | 44, 133, 252, 254 / 44, 133, 252, 254 |
| routers/counterfactual.py | 2/2 | 0 | — | 61, 91, 132 / 132 |
| routers/dashboard.py | 16/16 | 6 | — | 137, 228, 497, 535, 701, 705, 707, 716, 783, 793 / 405, 413, 497, 667, 705, 793 |
| routers/diagnostics.py | 3/3 | 0 | — | — / — |
| routers/entities.py | 15/15 | 32 | — | 40, 61, 113, 152, 182, 202, 258, 279, 291, 303, 355, 357, 395, 429, 435, 448, 466, 472, 492, 506, 509, 514, 517, 548, 553, 557 / 291, 435 |
| routers/entity_dream.py | 6/6 | 1 | — | 81, 95, 100, 123, 128, 144, 181, 194, 225, 234 / 81, 100 |
| routers/entity_epochs.py | 3/3 | 1 | — | 36, 44, 54, 111 / 36, 44, 111 |
| routers/entity_importance.py | 1/1 | 0 | — | 36, 101, 102, 104, 122, 131, 134, 158 / 36 |
| routers/events.py | 4/4 | 0 | — | 84, 89, 91, 93, 141, 144 / 89 |
| routers/expertise_demand.py | 8/8 | 0 | — | 286, 397 / — |
| routers/expertise_ingest.py | 4/4 | 4 | — | 60, 123, 158, 165, 235 / — |
| routers/expertise_policy.py | 5/5 | 29 | — | 30, 92 / — |
| routers/expertise_review.py | 4/4 | 4 | — | 96, 124, 159 / — |
| routers/expertise_scan.py | 9/9 | 17 | — | 115, 132, 147, 223, 226, 262, 277, 288, 311, 325, 327, 330, 346, 362, 366, 383, 385 / 262, 342 |
| routers/extractors.py | 5/5 | 17 | — | — / — |
| routers/features.py | 1/7 | 1 | agents, qualification, ip_allowlist, policy_defaults, space_event, space_entity | 90, 99 / — |
| routers/feedback.py | 8/8 | 2 | — | 71, 81, 100, 102, 106, 159, 186, 192, 245, 247, 253, 255, 338, 404 / 245, 247, 438 |
| routers/gate.py | 1/1 | 2 | — | — / — |
| routers/health.py | 3/3 | 3 | — | 36 / 61, 73 |
| routers/jev.py | 2/2 | 0 | — | 24, 48 / — |
| routers/judgment.py | 5/5 | 0 | — | 137, 209 / — |
| routers/ledger.py | 1/1 | 1 | — | 66, 73, 75, 115 / — |
| routers/mcp.py | 1/1 | 1 | — | — / — |
| routers/pricing.py | 2/2 | 0 | — | — / 9 |
| routers/regime.py | 5/5 | 1 | — | 76, 88, 98 / — |
| routers/register.py | 2/2 | 0 | — | 62, 76 / 76 |
| routers/score.py | 3/3 | 5 | — | 66, 83, 106, 118 / — |
| routers/spaces.py | 11/11 | 14 | — | 195, 249, 254, 258, 316, 319, 345, 351, 353, 358, 406 / — |
| routers/temporal.py | 3/3 | 0 | — | 32, 84, 105, 113, 163 / 32 |
| routers/tenants.py | 0/0 | 0 | — | — / — |
| routers/transfer.py | 11/11 | 23 | — | 46, 54, 148, 157 / — |
| routers/uncertainty.py | 3/3 | 0 | — | — / — |
| routers/usage.py | 1/1 | 0 | — | — / — |
| routers/verify.py | 1/1 | 4 | — | 49, 53, 55, 59, 79 / — |
| routers/webhooks.py | 5/5 | 1 | — | 30, 36, 46, 71, 79, 84, 119, 157, 161, 180, 184, 199, 214 / 36, 46, 119, 214 |
| safety/__init__.py | 0/0 | 0 | — | — / — |
| safety/audit.py | 7/7 | 17 | — | 70 / 107 |
| safety/entity_keys.py | 4/4 | 9 | — | 48, 51, 58 / — |
| safety/extractor_credentials.py | 3/3 | 15 | — | 34 / 34 |
| safety/extractor_destination.py | 3/3 | 17 | — | 58 / — |
| safety/hook_keys.py | 4/4 | 1 | — | 16, 44 / — |
| safety/zdr.py | 3/3 | 0 | — | 23, 34, 44 / — |
| score_trace.py | 5/5 | 59 | — | — / — |
| scoring/__init__.py | 0/0 | 0 | — | — / — |
| scoring/adapter_admission.py | 2/2 | 7 | — | 31, 42, 62, 70, 77, 150 / 77, 149 |
| scoring/checkpoint.py | 3/3 | 16 | — | 34, 40, 48 / — |
| scoring/cohort.py | 7/7 | 0 | — | — / — |
| scoring/counterfactual.py | 2/2 | 0 | — | 40, 42, 80, 85, 90, 95, 99, 102, 108, 111, 154, 181 / 40 |
| scoring/counterfactual_result.py | 3/3 | 0 | — | — / — |
| scoring/entity_factors.py | 2/2 | 2 | — | 35, 42, 46, 48, 58, 61, 66, 72, 75, 91, 94, 97, 106, 119, 123, 137 / — |
| scoring/entity_importance.py | 4/6 | 0 | ImportanceProjection.ranking, scorer_supported_final_count | 81, 88, 94, 142, 145, 155, 195 / — |
| scoring/epochs.py | 8/10 | 17 | EpochRegistry.runtime, activate_persisted_epoch | 61, 68, 145, 185, 190 / — |
| scoring/evidence.py | 2/2 | 4 | — | 65, 81, 87, 123, 132 / 87, 132 |
| scoring/expertise_extraction.py | 7/7 | 15 | — | 167 / 188 |
| scoring/expertise_geometry.py | 3/3 | 9 | — | 97, 115 / — |
| scoring/expressions.py | 3/4 | 1 | CompiledExpression.to_dict | 25, 44, 76, 82, 101, 110, 115, 125, 140, 144, 153, 156, 160, 176, 179, 185, 197, 200, 203 / — |
| scoring/external_adapters.py | 9/9 | 11 | — | 88, 133, 165, 168, 193 / 168 |
| scoring/extractor_adapters.py | 4/4 | 9 | — | 62, 91 / — |
| scoring/gate.py | 3/3 | 13 | — | — / — |
| scoring/graduation.py | 8/9 | 0 | GraduationLedger.summary | 83 / — |
| scoring/jev_measure.py | 1/1 | 0 | — | — / — |
| scoring/judgment_capital.py | 1/1 | 0 | — | — / 12 |
| scoring/oracle.py | 1/1 | 4 | — | 53 / — |
| scoring/scorer_wrapper.py | 5/6 | 20 | admit | 49, 52, 59, 62 / — |
| scoring/transfer.py | 12/13 | 13 | restore_scorer | 147, 159, 232, 251, 253, 256 / — |
| scoring/transfer_analytics.py | 2/2 | 0 | — | — / — |
| scoring/uncertainty.py | 1/1 | 9 | — | — / — |
| selftest.py | 3/3 | 2 | — | 71, 103 / 93 |
| storage/__init__.py | 0/0 | 0 | — | — / — |
| storage/brain_queue.py | 17/18 | 4 | InMemoryJobQueue.initialize | 118, 139 / — |
| storage/database_url.py | 2/2 | 2 | — | — / — |
| storage/decision_chaining.py | 7/7 | 5 | — | 141 / 131, 162 |
| storage/entity_binding.py | 1/1 | 0 | — | — / — |
| storage/entity_cache.py | 8/9 | 1 | EntityCache.clear | 62, 106 / — |
| storage/entity_dream.py | 9/11 | 1 | cancel_entity, cancel_tenant | 51, 73, 75, 81, 83, 88, 94, 96, 125, 147, 249, 258 / 51 |
| storage/entity_erasure.py | 5/5 | 12 | — | 105, 108, 112, 152 / — |
| storage/entity_hooks.py | 2/2 | 0 | — | — / 42 |
| storage/entity_snapshot.py | 8/8 | 9 | — | 88, 92, 102, 118, 142, 149 / 102 |
| storage/erasure.py | 16/17 | 34 | ErasureJournal.entity_status | 92, 101, 135, 139, 143, 152, 160 / — |
| storage/expertise_intake.py | 12/12 | 23 | — | 127, 253, 277, 282, 286, 288, 291 / — |
| storage/expertise_retention.py | 7/7 | 0 | — | — / 35 |
| storage/expertise_visibility.py | 4/4 | 9 | — | 35, 54, 92 / 35, 91 |
| storage/extractor_registry.py | 11/12 | 17 | ExtractorRegistry.deregister | 86, 164, 168, 173, 181, 204, 223 / 131, 204, 223 |
| storage/flows.py | 9/9 | 22 | — | 220, 226, 240, 243, 248, 291, 325, 344, 377, 392, 460, 492, 497, 503, 508, 518, 532, 555, 620, 631, 634, 638, 643, 669, 728, 735, 743, 751, 753, 766, 785, 790, 798, 802, 806, 842, 849 / 220, 766, 806 |
| storage/postgres.py | 31/34 | 34 | PostgresStore.erase_entity, PostgresStore.suspend, PostgresStore.observation | 454 / — |
| storage/purge.py | 3/3 | 0 | — | — / — |
| storage/schema.py | 2/2 | 1 | — | — / — |
| storage/seal_legacy.py | 1/2 | 0 | main | 19, 40 / — |
| timing.py | 7/7 | 35 | — | 17, 21, 30, 33, 45 / 21, 30, 45 |
| webhook_destination.py | 1/1 | 18 | — | 10, 14 / 14 |
| worker.py | 7/8 | 0 | connector_dream_tick | 357 / 206, 208, 318 |

Total **788/836**. Unobserved explicit raise sites **636**, exception-handler entries **118**.

## HTTP operations

Each count is a distinct pytest node ID with an observed response for this method and canonical route template. Tests may appear in multiple columns. Public OpenAPI and static mounts use different dispatch. HTTP instrumentation observes TestClient and loopback httpx clients, with an additional ASGI async-client pass. Counts combine diagnostic and qualification runs and targeted endpoint checks, deduplicated by test ID. Browser traffic and direct handler calls can provide additional coverage.

| Method and path | Distinct tests | 2xx | 4xx/5xx | Observed status codes |
|---|---:|---:|---:|---|
| DELETE `/v1/entities/{entity_id}` | 37 | 33 | 5 | 204, 401, 404 |
| DELETE `/v1/entities/{entity_id}/links/{link_id}` | 5 | 3 | 2 | 204, 401 |
| DELETE `/v1/spaces/{space_id}` | 103 | 100 | 6 | 204, 401, 403, 404, 503 |
| DELETE `/v1/spaces/{space_id}/chain/{chain_id}` | 8 | 6 | 4 | 204, 401, 404 |
| DELETE `/v1/spaces/{space_id}/extractors/{name}` | 4 | 2 | 2 | 204, 401 |
| DELETE `/v1/spaces/{space_id}/propagation-rules/{rule_id}` | 3 | 1 | 2 | 204, 401 |
| DELETE `/v1/spaces/{space_id}/webhooks/{hook_id}` | 7 | 4 | 3 | 200, 401, 404 |
| DELETE `/v1/tenants/{tenant_id}/keys/{key_id}` | 4 | 2 | 2 | 204, 401 |
| GET `/health` | 60 | 56 | 9 | 200, 503 |
| GET `/health/deep` | 6 | 4 | 3 | 200, 503 |
| GET `/openapi.json` | 2 | 2 | 0 | 200 |
| GET `/pricing` | 3 | 3 | 0 | 200 |
| GET `/pricing/api` | 3 | 3 | 0 | 200 |
| GET `/v1/admin/logs` | 7 | 5 | 3 | 200, 403, 422 |
| GET `/v1/agents` | 4 | 1 | 3 | 200, 401 |
| GET `/v1/audit` | 6 | 2 | 5 | 200, 401, 422 |
| GET `/v1/connectors` | 5 | 1 | 4 | 200, 401, 429 |
| GET `/v1/connectors/google_calendar/status` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/connectors/hubspot/status` | 4 | 1 | 3 | 200, 401 |
| GET `/v1/connectors/resolution/candidates` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/connectors/resolution/stats` | 4 | 2 | 2 | 200, 401 |
| GET `/v1/connectors/slack/status` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/dashboard/accuracy-by-category` | 5 | 2 | 3 | 200, 401 |
| GET `/v1/dashboard/connectors` | 9 | 6 | 4 | 200, 401 |
| GET `/v1/dashboard/dream` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/dashboard/entities` | 9 | 6 | 3 | 200, 401 |
| GET `/v1/dashboard/entities/{entity_id}/detail` | 4 | 1 | 3 | 200, 401, 404 |
| GET `/v1/dashboard/entities/{entity_id}/timeline` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/dashboard/feedback-queue` | 7 | 4 | 3 | 200, 401 |
| GET `/v1/dashboard/gate-timeline` | 6 | 3 | 3 | 200, 401 |
| GET `/v1/dashboard/merge-candidates` | 6 | 4 | 2 | 200, 401 |
| GET `/v1/dashboard/overview` | 10 | 5 | 5 | 200, 401, 404 |
| GET `/v1/dashboard/recent-decisions` | 6 | 3 | 3 | 200, 401 |
| GET `/v1/dashboard/request-log` | 6 | 3 | 3 | 200, 401 |
| GET `/v1/dream/patterns` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/dream/status` | 5 | 3 | 2 | 200, 401 |
| GET `/v1/entities` | 6 | 4 | 3 | 200, 400, 401 |
| GET `/v1/entities/{entity_id}` | 10 | 5 | 5 | 200, 401, 404, 410 |
| GET `/v1/entities/{entity_id}/config` | 5 | 2 | 3 | 200, 401, 404 |
| GET `/v1/entities/{entity_id}/links` | 5 | 3 | 2 | 200, 401 |
| GET `/v1/entities/{entity_id}/links/page` | 3 | 1 | 3 | 200, 401, 422 |
| GET `/v1/entities/{entity_id}/timeline` | 9 | 5 | 4 | 200, 401, 404, 410 |
| GET `/v1/entities/{entity_id}/validity` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/events/mapping` | 5 | 2 | 3 | 200, 401 |
| GET `/v1/events/stats` | 8 | 5 | 3 | 200, 401 |
| GET `/v1/health` | 3 | 2 | 1 | 200, 503 |
| GET `/v1/ip-allowlist` | 4 | 1 | 3 | 200, 401 |
| GET `/v1/mcp/tools` | 7 | 2 | 5 | 200, 401, 429 |
| GET `/v1/qualification` | 4 | 1 | 3 | 200, 401 |
| GET `/v1/spaces` | 318 | 307 | 17 | 200, 401, 403, 429, 503 |
| GET `/v1/spaces/route` | 44 | 36 | 15 | 200, 401, 404, 409, 503 |
| GET `/v1/spaces/{space_id}/agents` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/agents/{agent_id}/gate` | 3 | 1 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/agents/{agent_id}/importance` | 3 | 1 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/audit` | 3 | 1 | 3 | 200, 401, 403 |
| GET `/v1/spaces/{space_id}/brain` | 19 | 15 | 6 | 200, 401, 403, 404 |
| GET `/v1/spaces/{space_id}/capital` | 4 | 1 | 3 | 200, 401, 429 |
| GET `/v1/spaces/{space_id}/chain` | 22 | 20 | 4 | 200, 401, 503 |
| GET `/v1/spaces/{space_id}/chain/history` | 27 | 21 | 6 | 200, 401, 404, 422 |
| GET `/v1/spaces/{space_id}/cohorts` | 60 | 54 | 8 | 200, 401, 404, 422, 503 |
| GET `/v1/spaces/{space_id}/cohorts/alerts` | 34 | 31 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/cohorts/{agent_id}` | 13 | 8 | 5 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/counterfactual` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/dashboard` | 6 | 3 | 4 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/dashboard/accuracy-by-category` | 4 | 2 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/dashboard/gate-timeline` | 4 | 2 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/dashboard/overview` | 4 | 2 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/dashboard/recent-decisions` | 4 | 2 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/dashboard/timeline` | 4 | 2 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/diff` | 5 | 2 | 3 | 200, 401, 422 |
| GET `/v1/spaces/{space_id}/dream/rules` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/dream/runs` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/dream/status` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/entities` | 4 | 2 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/entities/{entity_id}/importance` | 5 | 3 | 3 | 200, 401, 403 |
| GET `/v1/spaces/{space_id}/entity-config` | 4 | 2 | 4 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/epochs` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/expertise/demand` | 25 | 21 | 9 | 200, 400, 401, 403, 404, 409 |
| GET `/v1/spaces/{space_id}/expertise/eligibility/{entity_id}` | 42 | 36 | 6 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/expertise/hints` | 28 | 26 | 4 | 200, 400, 401 |
| GET `/v1/spaces/{space_id}/expertise/policy` | 62 | 59 | 3 | 200, 401, 403 |
| GET `/v1/spaces/{space_id}/expertise/scans/{scan_id}` | 12 | 6 | 8 | 200, 202, 401, 404, 410 |
| GET `/v1/spaces/{space_id}/expertise/scans/{scan_id}/status` | 15 | 11 | 5 | 200, 401, 404, 410 |
| GET `/v1/spaces/{space_id}/extractors` | 9 | 7 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/extractors/{name}/health` | 21 | 12 | 15 | 200, 401, 404, 409, 429 |
| GET `/v1/spaces/{space_id}/feedback` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/feedback/history` | 13 | 11 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/feedback/pending` | 6 | 4 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/feedback/stats` | 22 | 18 | 4 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/gate` | 144 | 137 | 8 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/graduation` | 9 | 3 | 6 | 200, 400, 401, 404 |
| GET `/v1/spaces/{space_id}/graduation/export` | 4 | 1 | 3 | 200, 401 |
| GET `/v1/spaces/{space_id}/graduation/summary` | 6 | 3 | 3 | 200, 401 |
| GET `/v1/spaces/{space_id}/importance/{entity_id}` | 4 | 1 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/jev` | 6 | 2 | 4 | 200, 401, 403 |
| GET `/v1/spaces/{space_id}/jev/report` | 8 | 5 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/judgment-capital` | 5 | 1 | 4 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/ledger` | 13 | 7 | 9 | 200, 400, 401, 402, 403, 404 |
| GET `/v1/spaces/{space_id}/propagation` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/propagation-rules` | 3 | 1 | 3 | 200, 401, 422 |
| GET `/v1/spaces/{space_id}/qualification` | 5 | 2 | 4 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/qualification/status` | 3 | 1 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/regimes` | 6 | 2 | 4 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/regimes/{regime_id}` | 3 | 1 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/scorer/diagnostics` | 20 | 17 | 5 | 200, 401, 404, 503 |
| GET `/v1/spaces/{space_id}/timeline` | 6 | 3 | 3 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/transfer` | 4 | 2 | 2 | 200, 401 |
| GET `/v1/spaces/{space_id}/transfer/history` | 38 | 34 | 5 | 200, 401, 404 |
| GET `/v1/spaces/{space_id}/transfer/preview` | 38 | 33 | 5 | 200, 401, 403, 404, 422 |
| GET `/v1/spaces/{space_id}/transfer/readiness` | 24 | 22 | 3 | 200, 401, 503 |
| GET `/v1/spaces/{space_id}/verify/queue` | 28 | 19 | 12 | 200, 401, 403, 404, 422, 503 |
| GET `/v1/spaces/{space_id}/verify/stats` | 22 | 19 | 4 | 200, 401, 403, 404 |
| GET `/v1/spaces/{space_id}/webhooks` | 8 | 3 | 5 | 200, 401, 402, 403 |
| GET `/v1/tenants/{tenant_id}/automation-report` | 7 | 5 | 2 | 200, 401 |
| GET `/v1/tenants/{tenant_id}/gate` | 5 | 3 | 3 | 200, 401, 403, 404 |
| GET `/v1/tenants/{tenant_id}/ip-allowlist` | 4 | 1 | 3 | 200, 401, 403 |
| GET `/v1/tenants/{tenant_id}/upgrade` | 3 | 1 | 3 | 200, 401, 404 |
| GET `/v1/tenants/{tenant_id}/usage` | 15 | 12 | 3 | 200, 401, 404 |
| GET `/v1/usage` | 78 | 74 | 4 | 200, 401 |
| PATCH `/v1/entities/{entity_id}` | 14 | 11 | 4 | 200, 401, 409, 410 |
| PATCH `/v1/spaces/{space_id}` | 7 | 2 | 5 | 200, 401, 403, 409, 422 |
| PATCH `/v1/spaces/{space_id}/agents/{agent_id}` | 7 | 5 | 2 | 200, 401 |
| PATCH `/v1/spaces/{space_id}/dream/schedules/{schedule_id}` | 4 | 1 | 3 | 200, 401, 403 |
| PATCH `/v1/spaces/{space_id}/webhooks/{hook_id}` | 5 | 2 | 3 | 200, 401, 404 |
| POST `/register` | 47 | 43 | 7 | 201, 409, 422, 429 |
| POST `/v1/admin/log-drain` | 8 | 8 | 2 | 200, 403, 413, 422 |
| POST `/v1/admin/set-tier` | 16 | 12 | 4 | 200, 401, 404, 422 |
| POST `/v1/agents` | 3 | 1 | 2 | 201, 401 |
| POST `/v1/auth/recover` | 5 | 5 | 1 | 200, 429 |
| POST `/v1/auth/recover/confirm` | 3 | 1 | 3 | 200, 400, 429 |
| POST `/v1/auth/register` | 10 | 8 | 4 | 200, 201, 422, 429, 503 |
| POST `/v1/billing/events` | 42 | 36 | 6 | 200, 400, 413 |
| POST `/v1/compat/systemone` | 13 | 5 | 8 | 200, 201, 401, 422 |
| POST `/v1/connectors/google_calendar/sync` | 5 | 3 | 2 | 200, 401 |
| POST `/v1/connectors/hubspot/sync` | 3 | 1 | 2 | 200, 401 |
| POST `/v1/connectors/resolution/candidates/{candidate_id}/resolve` | 5 | 2 | 3 | 200, 401, 403 |
| POST `/v1/connectors/slack/sync` | 4 | 1 | 3 | 200, 401, 403 |
| POST `/v1/dashboard/connectors/{provider}/sync` | 7 | 2 | 5 | 200, 401, 403, 404, 409 |
| POST `/v1/dashboard/dream/trigger` | 4 | 1 | 3 | 200, 401 |
| POST `/v1/dashboard/feedback/{feedback_id}/resolve` | 4 | 1 | 3 | 200, 401, 403 |
| POST `/v1/dashboard/merge/{candidate_id}/resolve` | 6 | 3 | 3 | 200, 401, 403 |
| POST `/v1/dream/trigger` | 7 | 5 | 2 | 200, 401 |
| POST `/v1/entities` | 328 | 323 | 5 | 201, 401, 403, 404, 413 |
| POST `/v1/entities/batch` | 5 | 1 | 4 | 200, 401, 404, 409 |
| POST `/v1/entities/{entity_id}/config` | 5 | 2 | 3 | 201, 401, 422 |
| POST `/v1/entities/{entity_id}/links` | 17 | 15 | 5 | 201, 401, 409, 422 |
| POST `/v1/events` | 16 | 11 | 8 | 202, 401, 403, 409, 422, 429 |
| POST `/v1/score` | 20 | 12 | 8 | 201, 401, 404, 409, 410, 422 |
| POST `/v1/spaces` | 1044 | 1024 | 80 | 200, 201, 401, 403, 409, 422, 503 |
| POST `/v1/spaces/{space_id}/agents` | 8 | 6 | 3 | 201, 401, 404 |
| POST `/v1/spaces/{space_id}/agents/{agent_id}/credentials` | 7 | 5 | 2 | 201, 401 |
| POST `/v1/spaces/{space_id}/chain` | 55 | 36 | 27 | 201, 401, 403, 404, 409, 422 |
| POST `/v1/spaces/{space_id}/counterfactual` | 7 | 3 | 6 | 200, 401, 404, 422, 429 |
| POST `/v1/spaces/{space_id}/counterfactual/compare` | 5 | 2 | 3 | 200, 401 |
| POST `/v1/spaces/{space_id}/dream/rules` | 7 | 5 | 2 | 201, 401 |
| POST `/v1/spaces/{space_id}/dream/runs` | 4 | 2 | 2 | 202, 401 |
| POST `/v1/spaces/{space_id}/dream/schedules` | 5 | 3 | 3 | 201, 401, 403 |
| POST `/v1/spaces/{space_id}/entities` | 4 | 2 | 2 | 201, 401 |
| POST `/v1/spaces/{space_id}/epochs` | 4 | 2 | 2 | 201, 401 |
| POST `/v1/spaces/{space_id}/epochs/{epoch_id}/activate` | 3 | 1 | 3 | 200, 401, 409 |
| POST `/v1/spaces/{space_id}/events` | 3 | 1 | 3 | 202, 401, 404, 422 |
| POST `/v1/spaces/{space_id}/expertise/ingest` | 87 | 74 | 40 | 201, 401, 403, 404, 409, 410, 422, 429, 503 |
| POST `/v1/spaces/{space_id}/expertise/scan` | 182 | 162 | 29 | 200, 202, 401, 403, 409, 413, 422, 429, 503 |
| POST `/v1/spaces/{space_id}/extractors` | 50 | 40 | 14 | 201, 401, 403, 409, 422 |
| POST `/v1/spaces/{space_id}/feedback` | 55 | 44 | 17 | 200, 401, 403, 404, 409, 422 |
| POST `/v1/spaces/{space_id}/feedback/implicit` | 7 | 3 | 6 | 200, 401, 403, 404 |
| POST `/v1/spaces/{space_id}/predict` | 14 | 8 | 6 | 200, 401, 403, 404, 422 |
| POST `/v1/spaces/{space_id}/propagation-rules` | 7 | 5 | 3 | 201, 401, 403, 409 |
| POST `/v1/spaces/{space_id}/regimes/{regime_id}/resolve` | 4 | 1 | 3 | 200, 401, 403 |
| POST `/v1/spaces/{space_id}/score` | 465 | 441 | 43 | 200, 201, 401, 402, 403, 404, 409, 410, 422, 429, 503 |
| POST `/v1/spaces/{space_id}/transfer/apply` | 39 | 33 | 7 | 200, 401, 403, 409, 422 |
| POST `/v1/spaces/{space_id}/transfer/revert` | 7 | 3 | 4 | 200, 401, 409 |
| POST `/v1/spaces/{space_id}/transfer/validate` | 7 | 3 | 4 | 200, 401, 404 |
| POST `/v1/spaces/{space_id}/verify` | 344 | 326 | 52 | 200, 400, 401, 403, 404, 409, 422, 503 |
| POST `/v1/spaces/{space_id}/warn` | 8 | 5 | 3 | 200, 401, 403 |
| POST `/v1/spaces/{space_id}/webhooks` | 15 | 10 | 5 | 201, 401, 422, 503 |
| POST `/v1/spaces/{space_id}/webhooks/{hook_id}/test` | 4 | 2 | 4 | 200, 401, 404 |
| POST `/v1/tenants` | 575 | 572 | 4 | 201, 401, 409 |
| POST `/v1/tenants/{tenant_id}/checkout` | 40 | 35 | 9 | 200, 401, 409, 502, 503 |
| POST `/v1/tenants/{tenant_id}/ip-allowlist` | 10 | 5 | 5 | 200, 401, 403, 422 |
| POST `/v1/tenants/{tenant_id}/keys` | 37 | 34 | 3 | 201, 401, 422 |
| POST `/v1/tenants/{tenant_id}/plan` | 44 | 37 | 7 | 200, 401, 422 |
| POST `/v1/tenants/{tenant_id}/portal` | 4 | 1 | 4 | 200, 401, 409 |
| PUT `/v1/events/mapping` | 11 | 7 | 4 | 200, 401, 422 |
| PUT `/v1/spaces/{space_id}` | 16 | 12 | 4 | 200, 401, 403, 422 |
| PUT `/v1/spaces/{space_id}/entity-config` | 15 | 13 | 2 | 200, 401 |
| PUT `/v1/spaces/{space_id}/expertise/policy` | 275 | 270 | 10 | 200, 401, 403, 409, 422 |
| PUT `/v1/spaces/{space_id}/extractors/{name}/credential` | 38 | 34 | 6 | 200, 401, 404, 409, 422 |
| PUT `/v1/spaces/{space_id}/feedback/config` | 22 | 20 | 3 | 200, 401, 404 |
| PUT `/v1/spaces/{space_id}/judgment-capital/config` | 4 | 1 | 3 | 200, 401 |
| PUT `/v1/tenants/{tenant_id}/conservation` | 12 | 10 | 12 | 200, 401, 409 |
| PUT `/v1/tenants/{tenant_id}/conservation-permissions/{key_id}` | 12 | 10 | 2 | 200, 401 |

192 normalized operations. Fewer than two observed tests: 0. Without an observed 2xx: 0. Without an observed error: 3.

## Unobserved returns and raises in security and eligibility checks

Enumerated from conditionals referencing tenancy, authorization, consent, leases, calibration, capacity and related fields. Lines below directly return or raise. An unobserved line is a candidate for a focused behavior test. Indirect helper calls and separate service processes need manual interpretation.

| Module | Unobserved lines | Guard |
|---|---:|---|
| agents/router.py | 63 | `role not in {None, 'owner'}` |
| agents/storage.py | 57 | `len(self.list(tenant_id, space_id)) >= 64` |
| agents/storage.py | 119 | `key_tenant_id is not None and key_tenant_id != tenant_id` |
| agents/storage.py | 124 | `role not in {'scorer', 'verifier', 'writer'}` |
| agents/storage.py | 127 | `key in self.credentials and self.credentials[key].agent_id != agent_id` |
| agents/storage.py | 183 | `write and principal.role != 'writer'` |
| agents/storage.py | 325 | `receipt is None or receipt.tenant_id != principal.tenant_id or receipt.space_id != principal.space_id` |
| agents/storage.py | 329 | `not principal.can_verify and principal.role not in {'owner', 'verifier'}` |
| agents/storage.py | 391 | `principal.agent_id != agent_id and principal.role != 'owner'` |
| billing/paddle.py | 258 | `tenant is None or account is None or (data.get('customer_id') and data['customer_id'] != tenant['paddle_customer_id'])` |
| connectors/google_calendar.py | 93 | `selected == 'live' and (not has_credentials)` |
| connectors/google_calendar.py | 235 | `not token` |
| connectors/google_calendar.py | 176 | `'sync token expired' in str(exc).lower() and sync_token` |
| connectors/slack.py | 208 | `error in {'invalid_auth', 'token_revoked', 'account_inactive', 'not_authed'}` |
| conservation/actor_api.py | 28 | `not request.app.state.settings.jm_v3_agents or not getattr(request.state, 'tenant_id', None)` |
| conservation/actor_api.py | 58 | `set(data['allowed_categories']) - set(config['categories']) or set(data['allowed_entity_types']) - {'raw', 'project', 'customer', 'person', 'system', 'initiative'} or set(data['gate_overrides']) - set(data['allowed_categories']) or any((v < 0 for v in data['gate_overrides'].values())) or (len(data['read_fields']) > 256)` |
| conservation/actor_api.py | 244 | `not row or category not in row['allowed_categories']` |
| conservation/actor_api.py | 88 | `await s.scalar(select(tenants.c.zdr).where(tenants.c.id == tenant))` |
| conservation/actor_api.py | 200 | `role not in {'scorer', 'verifier'} or role != body.role or (body.can_verify and role != 'verifier')` |
| conservation/actor_api.py | 204 | `await s.scalar(select(db.credentials.c.agent_id).filter_by(tenant_id=tenant, key_id=kid))` |
| conservation/api.py | 75 | `getattr(request.state, 'tenant_id', None) != tenant or getattr(request.state, 'key_role', None) != 'owner'` |
| conservation/api.py | 113 | `getattr(request.state, 'tenant_id', None) != tenant` |
| conservation/api.py | 84 | `not await s.scalar(select(api_keys.c.id).filter_by(id=caller, tenant_id=tenant, role='owner', revoked_at=None).with_for_update())` |
| conservation/api.py | 93 | `not await s.scalar(select(api_keys.c.id).where(api_keys.c.id == str(key_id), api_keys.c.tenant_id == tenant, api_keys.c.role == 'owner', api_keys.c.revoked_at.is_(None)))` |
| conservation/budget.py | 54 | `not await s.scalar(select(tenants.c.id).where(tenants.c.id == tenant).with_for_update())` |
| conservation/integration.py | 59 | `not fields or not await engine.admitted(s, tenant, space)` |
| conservation/integration.py | 197 | `lease is None` |
| conservation/partitions.py | 115 | `not enabled or not bound['active'] or bound['space_id'] != space or (bound['agent_id'] != claimed) or (not verify and (not read) and (bound['role'] != 'scorer')) or (verify and (not bound['can_verify']))` |
| conservation/partitions.py | 128 | `not row or category not in row['allowed_categories']` |
| conservation/partitions.py | 139 | `'raw' not in agent['allowed_entity_types'] or not set(factors or {}) <= set(agent['read_fields'])` |
| conservation/partitions.py | 175 | `kind not in agent['allowed_entity_types'] or not set(visible) <= set(agent['read_fields'])` |
| logging_handler.py | 25 | `min(batch_size, capacity, interval, shutdown_timeout) <= 0` |
| middleware/fence.py | 55 | `tenant is None` |
| middleware/fence.py | 44 | `entity is not None and (tenant, entity) in getattr(request.app.state, 'retired_entity_keys', set())` |
| middleware/request_log.py | 48 | `tenant_id is None` |
| policy.py | 104 | `(await resolve_db(session, tenant, day)).id != space_id` |
| policy.py | 107 | `await session.scalar(text('SELECT 1 FROM entity_erasure_barriers WHERE space_id=:space'), {'space': str(space_id)})` |
| propagation/router.py | 34 | `not await admitted(s, tenant, space)` |
| propagation/router.py | 125 | `not await admitted(s, tenant, str(space_id))` |
| propagation/router.py | 197 | `not await admitted(s, tenant, str(space_id))` |
| propagation/rules.py | 36 | `not isinstance(options, dict) or set(options) - allowed or data.keys() & options.keys()` |
| propagation/worker.py | 47 | `not await admitted(s, tenant, candidate['space_id'])` |
| propagation/worker.py | 82 | `scope is None or not await admitted(s, scope.tenant_id, scope.space_id)` |
| propagation/worker.py | 107 | `not await s.scalar(select(slots.c.tenant_id).where(*owned, slots.c.lease_until > now).with_for_update())` |
| routers/admin.py | 248 | `not await revoke_common_key(_store(request), str(tenant_id), str(key_id))` |
| routers/admin.py | 402 | `not approved` |
| routers/auth.py | 68 | `not await store.activate_registration(tenant_id, key_id)` |
| routers/auth.py | 111 | `row is None or row.recovery_token_hash is None or row.recovery_token_expires is None` |
| routers/auth.py | 116 | `expiry <= now or not hmac.compare_digest(row.recovery_token_hash, digest)` |
| routers/auth.py | 119 | `store.journal is not None and await store.journal.requested(tenant_id)` |
| routers/billing.py | 59 | `not verify_signature(raw, request.headers.get('Paddle-Signature'), os.environ.get('PADDLE_WEBHOOK_SECRET', ''))` |
| routers/brain.py | 79 | `category is not None and category not in allowed` |
| routers/chains.py | 102 | `row and str(row.tenant_id) == tenant` |
| routers/chains.py | 135 | `getattr(request.state, 'zdr', False) or tenant in request.app.state.zdr_tenants` |
| routers/cohorts.py | 142 | `await session.scalar(select(spaces.c.id).where(spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None))) is None` |
| routers/cohorts.py | 116 | `(tenant, space_id) not in state.spaces` |
| routers/counterfactual.py | 46 | `getattr(request.state, 'rate_limit_exempt', False)` |
| routers/dashboard.py | 85 | `(tenant, space_id, category) in getattr(request.app.state, 'regime_closed', set())` |
| routers/entities.py | 61 | `not _feature_enabled(request, tenant) and request.app.state.store is not None` |
| routers/entities.py | 177 | `getattr(request.state, 'rate_limit_exempt', False)` |
| routers/entities.py | 466 | `_memory_entity(request, tenant, entity_id) is None` |
| routers/entities.py | 514 | `await _db_entity(session, tenant, entity_id, lock=True) is None` |
| routers/entities.py | 279 | `payload.external_key is not None and any((owner == tenant and row.get('entity_type') == payload.entity_type and (row.get('external_key') == payload.external_key) for (owner, _), row in request.app.state.entities.items()))` |
| routers/entities.py | 395 | `await _db_entity(session, tenant, entity_id) is None` |
| routers/entities.py | 448 | `await _db_entity(session, tenant, entity_id) is None` |
| routers/entities.py | 472 | `await _db_entity(session, tenant, entity_id) is None` |
| routers/entities.py | 506 | `_memory_entity(request, tenant, entity_id) is None` |
| routers/entity_dream.py | 128 | `rule is None or rule['tenant_id'] != tenant or rule['space_id'] != space_id` |
| routers/entity_dream.py | 181 | `rule is None or rule['tenant_id'] != tenant or rule['space_id'] != space_id` |
| routers/entity_dream.py | 225 | `row is None or row['tenant_id'] != tenant or row['space_id'] != space_id` |
| routers/entity_importance.py | 122 | `not _enabled(request, tenant)` |
| routers/events.py | 53 | `getattr(request.state, 'rate_limit_exempt', False)` |
| routers/expertise_policy.py | 30 | `request.app.state.store is None and (not _feature_enabled(request, tenant))` |
| routers/expertise_scan.py | 132 | `not isinstance(adapter, Plugin) or not adapter.token or bundle is None or (str(source.source_ref) not in adapter.source_refs) or (str(bundle.registration_id) != adapter.registration_id) or (bundle.registration_revision != adapter.info.revision) or (not adapter.supports(source.input.kind)) or (adapter.region != bundle.provider_region) or (bundle.provider_retention_days != 0)` |
| routers/expertise_scan.py | 226 | `approved(reader, source) != bundle` |
| routers/expertise_scan.py | 327 | `revision != tx.policy.revision or approved(tx, source) != bundle` |
| routers/expertise_scan.py | 311 | `not pending or pending['status'] != 'pending' or row['expires_at'] <= server_now() or (current.policy.revision != revision) or (approved(current, source) != bundle)` |
| routers/feedback.py | 338 | `await store.space(tenant, str(space_id)) is None` |
| routers/jev.py | 48 | `(tenant, space_id) not in request.app.state.spaces` |
| routers/score.py | 66 | `as_of is not None and memory_policy(request, tenant, as_of).id != space_id` |
| routers/temporal.py | 84 | `(await session.execute(select(spaces.c.id).where(spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)))).first() is None` |
| routers/temporal.py | 163 | `(await session.execute(select(spaces.c.id).where(spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)))).first() is None` |
| routers/temporal.py | 113 | `(await session.execute(select(entities.c.id).where(entities.c.id == str(entity_id), entities.c.tenant_id == tenant))).first() is None` |
| routers/verify.py | 53 | `decision is None or decision.tenant != tenant or decision.space_id != space_id` |
| routers/verify.py | 79 | `pending_review and payload.receipt_id in request.app.state.feedback_engine.corrected_receipts(tenant, space_id)` |
| routers/webhooks.py | 79 | `not await session.scalar(select(spaces.c.id).where(spaces.c.tenant_id == tenant, spaces.c.id == str(space_id), spaces.c.deleted_at.is_(None)).with_for_update())` |
| safety/audit.py | 70 | `not tenant_locked and (not await store.lock_tenant(tenant_id))` |
| safety/zdr.py | 44 | `key_version < 1 or not tenant_secret` |
| scoring/oracle.py | 53 | `evidence.tenant != decision.tenant or evidence.receipt_id != decision.receipt_id or evidence.reference_id != decision.reference_id` |
| storage/entity_erasure.py | 104 | `replay and await journal.entity_status_any(tenant_id, entity_text)` |
| storage/entity_snapshot.py | 92 | `peer is None or str(peer['space_id']) != str(space_id) or str(peer['tenant_id']) != tenant` |
| storage/erasure.py | 143 | `await conn.run_sync(lambda sync: inspect(sync).has_table('tenants'))` |
| storage/erasure.py | 139 | `await conn.scalar(text("SELECT to_regclass('jm.tenants') IS NOT NULL OR to_regclass('public.tenants') IS NOT NULL"))` |
| storage/expertise_intake.py | 253 | `(tenant, sid) in getattr(state, 'entity_erasure_barriers', {})` |
| storage/expertise_intake.py | 277 | `not await session.scalar(owner) or not await session.scalar(allowed)` |
| storage/expertise_intake.py | 282 | `not state.store.journal or len(os.environ.get('ZDR_MASTER_KEY', '').encode()) < 32` |
| storage/expertise_intake.py | 286 | `await barrier(session, str(sid)) or await state.store.deletion_journal().requested(tenant)` |
| storage/extractor_registry.py | 310 | `not isinstance(adapter, Plugin) or adapter.token is None` |
| storage/extractor_registry.py | 86 | `tenant_id != self.store.tenant` |
| storage/extractor_registry.py | 113 | `not row or str(self.store.space.id) not in row['approved_spaces']` |
| storage/extractor_registry.py | 168 | `not tx.policy.external_extraction or not set(config.source_refs).issubset(tx.policy.source_refs)` |
| storage/extractor_registry.py | 181 | `tx.session is None and any((kind == registrations.name and r['tenant_id'] == tenant_id and (r['name'] == config.name) and (r['space_id'] != str(tx.space.id)) for (kind, _), r in tx.request.app.state.expertise_records.items()))` |
| storage/flows.py | 492 | `tenant_row is None` |
| storage/flows.py | 508 | `actor and tenant_row['zdr']` |
| storage/flows.py | 518 | `bool(tenant_row['zdr'])` |
| storage/flows.py | 634 | `incoming != await decision_chaining.db_inputs(session, tenant, space_id, payload.reference.reference_id, config)` |
| storage/flows.py | 849 | `not verify_commitment(row['request_hash'], tenant, space_id, row['request_key'], original, row['mac_key_version'], tenant_secret=_secret(settings, row['mac_key_version']), factor_order=config.factors)` |
| storage/postgres.py | 232 | `reservation is None or await session.scalar(select(api_keys.c.id).where(api_keys.c.tenant_id == tenant_id, api_keys.c.role == 'owner', api_keys.c.revoked_at.is_(None)).limit(1))` |
| storage/seal_legacy.py | 19 | `not os.environ.get('ZDR_MASTER_KEY', '').strip()` |
