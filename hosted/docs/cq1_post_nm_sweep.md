# CQ-1 post-NM release review

The targeted pre-change groups passed 95 and 35 tests at `ef95c97`. This review covers the hosted and SDK Python trees. The inventory contained 287 tracked Python files before the sweep and 288 afterward. An AST pass parsed every file. Runtime checks focused on public entry points, retained state, authorization, process restart and database transactions.

## Findings

The 26 findings below comprise 8 P0, 15 P1 and 3 P2. Each row names the location of the fix. Related changes on the same data path share one row.

| Severity | Area | Location | Failure and fix |
|---|---|---|---|
| P0 | Security | [hosted/jm_hosted/routers/events.py:77](../jm_hosted/routers/events.py#L77) | A retention-restricted tenant could submit arbitrary source data to the enrichment queue. Ingestion now checks the authenticated retention flag before normalization or storage. |
| P0 | Integrity / concurrency | [hosted/jm_hosted/events/inbox.py:55](../jm_hosted/events/inbox.py#L55) | Accepted events, mappings and deduplication records lived in one process. A restart lost accepted work, and two workers could accept the same key. The hosted path now uses the existing tenant-scoped connector inbox, encrypted envelopes and a transaction shared with admission checks. The key is bound to the canonical payload for 24 hours. |
| P0 | Conservation | [hosted/jm_hosted/storage/flows.py:432](../jm_hosted/storage/flows.py#L432) | Issuance and status reads could return an open database gate despite a durable closure. They now consult regime and qualification records, as do queued feedback and the dashboard’s current gate display. |
| P0 | Conservation / transfer | [hosted/jm_hosted/scoring/transfer.py:38](../jm_hosted/scoring/transfer.py#L38) | Overwrite reset the scorer but reused the old recipient’s receipt window. Apply and revert now establish a fresh recipient evidence boundary. Both storage modes use it for space-level scoring, verification and gate reads. Donor status remains provenance. |
| P0 | Integrity / transfer | [hosted/jm_hosted/routers/spaces.py:328](../jm_hosted/routers/spaces.py#L328) | Database revert trusted the rollback payload before re-signing it. Revert now verifies the original checkpoint MAC, revision and tensor using the original key version before restoring. |
| P0 | Integrity / SDK | [sdk/src/jm_sdk/client.py:471](../../sdk/src/jm_sdk/client.py#L471) | The SDK treated a nonempty string as overwrite consent and automatically retried transfer mutations after an uncertain response. Both API and SDK require boolean consent. Apply and revert suppress automatic transport retries. Event retries reuse one generated key. |
| P0 | Migration safety | [hosted/migrations/versions/034_cross_domain_transfer.py:49](../migrations/versions/034_cross_domain_transfer.py#L49) | Revisions 030–034 could discard intake, feedback, qualification or audit records. Each downgrade checks its affected tables before the first destructive operation. Revision 034 also checks for incompatible transfer ledger markers before rebuilding constraints. |
| P0 | Integrity / feedback ordering | [hosted/jm_hosted/routers/feedback.py:292](../jm_hosted/routers/feedback.py#L292) | Concurrent PostgreSQL drains could read the same pending preferences and overwrite a newer scorer revision. Drains now lock the recipient scorer before reading its revision and lock pending feedback in timestamp and ID order. |
| P1 | Security / MCP | [hosted/jm_hosted/mcp_server.py:62](../jm_hosted/mcp_server.py#L62) | The MCP score tool omitted the UUID idempotency header required by the hosted API. It now supplies a key and its forwarding test validates the UUID. |
| P1 | Security / contract | [hosted/jm_hosted/routers/events.py:131](../jm_hosted/routers/events.py#L131) | A non-owner could replace the tenant’s ingestion mapping, and a malformed sample silently disabled validation. Mapping writes now require owner access and reject non-object samples. |
| P1 | Concurrency | [hosted/jm_hosted/routers/spaces.py:188](../jm_hosted/routers/spaces.py#L188) | Transfer could race scoring, verification or another revert. Apply and revert now hold an exclusive tenant lifecycle lock through the snapshot, count, ledger and state writes. Recipient and donor locks use a deterministic order. |
| P1 | Integrity / graduation | [hosted/jm_hosted/scoring/graduation.py:154](../jm_hosted/scoring/graduation.py#L154) | Verification previously committed before graduation and a replay or status read could append stale evidence. The database ledger now commits with the original verification. Issuance records level changes when pending receipts dilute coverage or evict verified evidence. Gate reads are read-only. Nested in-memory evidence is copied on entry and return. |
| P1 | Integrity / transfer | [hosted/jm_hosted/routers/spaces.py:185](../jm_hosted/routers/spaces.py#L185) | Applying a transfer to a promoted recipient assumed the previous level was SHADOW. That could fail after changing in-memory state or misstate database history. Both paths now use the recorded previous level and record demotion on revert when due. |
| P1 | Conservation / Dream | [hosted/jm_hosted/events/inbox.py:127](../jm_hosted/events/inbox.py#L127) | A worker without the API process’s gate cache could enrich closed scopes. Manual and scheduled durable webhook consumption check regime and qualification state. Scoped checks allow eligible sibling categories to proceed. |
| P1 | Conservation / simulation | [hosted/jm_hosted/scoring/counterfactual.py:205](../jm_hosted/scoring/counterfactual.py#L205) | A policy override could train its clone below the conservation floor or past a current closure. Simulation now applies the shared 100-receipt gate and then the policy thresholds. Responses identify the current-checkpoint and immediate-feedback assumptions. |
| P1 | API / SDK | [sdk/src/jm_sdk/client.py:211](../../sdk/src/jm_sdk/client.py#L211) | The SDK rejected the server’s JSON array for a successful comparison. The transport now accepts that array and the server preserves policy names. A transport-level test checks the returned list. |
| P1 | API / replay | [hosted/jm_hosted/routers/counterfactual.py:53](../jm_hosted/routers/counterfactual.py#L53) | Replay loaded the whole space and joined a separately read set of outcomes. The database reads a bounded receipt window, outcomes and checkpoint from one snapshot. Missing factors produce a validation error for policies requiring them. The inspection list includes changed decisions without outcomes. |
| P1 | API / graduation | [hosted/jm_hosted/routers/judgment.py:184](../jm_hosted/routers/judgment.py#L184) | The summary stopped at its first 100 entries and SQLite could return timezone-naive timestamps. The latest transition is now computed per category over the whole ledger and timestamps are normalized to UTC. Date and cursor inputs are checked consistently. |
| P1 | API / judgment capital | [hosted/jm_hosted/routers/judgment.py:75](../jm_hosted/routers/judgment.py#L75) | Unattributed case references were counted as contributors and growth used the last three populated issuance months. The inputs now use known agent IDs and three consecutive calendar months of actual verifications. Config writes are serialized and reject nonfinite costs. |
| P1 | Security / history | [hosted/jm_hosted/routers/spaces.py:254](../jm_hosted/routers/spaces.py#L254) | History responses included rollback state, centroid packages and integrity tags. Both storage paths now return provenance and enforce active recipient ownership. |
| P1 | Dashboard | [hosted/jm_hosted/routers/dashboard.py:665](../jm_hosted/routers/dashboard.py#L665) | A repeated database resolution could overwrite a previous feedback disposition. The transaction now locks the row and checks its disposition. Merge pagination also filters resolved candidates before applying the page limit. |
| P1 | Readiness / coverage | [hosted/jm_hosted/db/migrate.py:8](../jm_hosted/db/migrate.py#L8) | A healthy deployment at head 034 failed readiness because the application expected 033. The migrated test fixture hid the mismatch with a monkeypatch. Readiness now expects 034 and the test obtains its expected revision independently from Alembic. |
| P2 | Schema consistency | [hosted/jm_hosted/db/models.py:353](../jm_hosted/db/models.py#L353) | SQLAlchemy’s graduation constraints still described revision 033. They now accept the same transfer provenance records as revision 034. |
| P2 | Input handling | [hosted/jm_hosted/events/__init__.py:60](../jm_hosted/events/__init__.py#L60) | Numeric factor coercion could raise on an integer outside float range. It now skips the unrepresentable factor consistently with other invalid factors. |
| P2 | MCP metadata | [hosted/jm_hosted/mcp_tools.py:58](../jm_hosted/mcp_tools.py#L58) | Nested tool schema dictionaries escaped through the registry’s shallow copy. Callers now receive independent copies. |
| P1 | Coverage | [hosted/tests/test_events.py:156](../tests/test_events.py#L156) | The new routes lacked a common missing-credentials check, and only in-process happy paths covered parts of ingestion. Regression coverage now includes 15 route/method combinations, concurrent admission, restart replay, cross-tenant stats, ZDR, ledger integrity and populated rollback refusal. |

## Verification scope

- **Security and API**. Checked the tenant dependency, bearer authentication, partition-bound key middleware and role requirements against the new routers. MCP calls go through the hosted HTTP surface. The credential-binding tests exercise the three provider adapters with local fixtures.
- **Integrity and concurrency**. The restart test uses two independently constructed FastAPI applications, two concurrent submissions of one key, a conflicting payload, a different tenant and a Dream trigger from each application. An additional PostgreSQL check used two independent connections for simultaneous admission and two simultaneous consumers. It produced one stored event and one processed event. The transfer integration test uses a migrated database and exercises apply, summary, revert and downgrade refusal. A PostgreSQL overwrite of a promoted recipient recorded PROPOSE to SHADOW, returned zero eligible verifications, omitted the rollback payload from history and refused revert after 51 new receipts.
- **Migrations**. Alembic reports one head, `034_cross_domain_transfer`. Revisions 027 and 028 already guard retained propagation and partition data. Revision 029 requires conservation to be disabled before downgrade. Revisions 030 through 034 now have populated-table preflights. Ten SQLite rollback probes each retained a sentinel row in a different protected table. The legacy provenance round trip now verifies that revisions 034 and 033 refuse to discard three seeded records. After explicitly draining them, it still checks the older attested-policy guard and restores the observation on upgrade.
- **Conservation**. Checked transfer provenance, recipient evidence eligibility, durable closures, verification replay and simulated clone updates. In a disposable PostgreSQL schema, 20 verified receipts opened the gate. A persisted closure then held issuance at SHADOW and blocked learning. Replaying an earlier verification preserved exactly two graduation entries, PROPOSE followed by SHADOW. A trial starts from the current checkpoint and treats known outcomes as immediately observable. Its output identifies those assumptions.
- **Dashboard and coverage**. Checked the connector, Dream and feedback/merge review paths against the registered providers and authenticated routes. Existing tests exercise empty, populated and error states. Added checks cover the release-head mismatch, a ledger longer than one page, UTC handling, unknown attribution, SDK list responses and retry safety.

## Verification results

| Check | Before the sweep | After fixes |
|---|---:|---:|
| Conservation, feedback, events, webhooks, MCP, counterfactuals, transfer and graduation | 95 passed | 103 passed |
| Entity importance, Dream enrichment and agent partitions | 35 passed | 35 passed |
| Full hosted | 859 passed, 5 skipped (prior session) | 868 passed, 5 skipped |
| Root, with the specified load-test exclusion | 800 passed, 1 deselected (prior session) | 800 passed, 1 deselected |
| CDK | — | 146 passed |
| SDK | — | 54 passed |
| Hosted mypy | — | 131 source files clean |

## Changed files

- [docs/session_state.md](../../docs/session_state.md)
- [hosted/docs/cq1_post_nm_sweep.md](cq1_post_nm_sweep.md)
- [hosted/jm_hosted/db/migrate.py](../jm_hosted/db/migrate.py)
- [hosted/jm_hosted/db/models.py](../jm_hosted/db/models.py)
- [hosted/jm_hosted/dream/enrichment.py](../jm_hosted/dream/enrichment.py)
- [hosted/jm_hosted/events/__init__.py](../jm_hosted/events/__init__.py)
- [hosted/jm_hosted/events/inbox.py](../jm_hosted/events/inbox.py)
- [hosted/jm_hosted/mcp_server.py](../jm_hosted/mcp_server.py)
- [hosted/jm_hosted/mcp_tools.py](../jm_hosted/mcp_tools.py)
- [hosted/jm_hosted/routers/connectors.py](../jm_hosted/routers/connectors.py)
- [hosted/jm_hosted/routers/counterfactual.py](../jm_hosted/routers/counterfactual.py)
- [hosted/jm_hosted/routers/dashboard.py](../jm_hosted/routers/dashboard.py)
- [hosted/jm_hosted/routers/events.py](../jm_hosted/routers/events.py)
- [hosted/jm_hosted/routers/feedback.py](../jm_hosted/routers/feedback.py)
- [hosted/jm_hosted/routers/gate.py](../jm_hosted/routers/gate.py)
- [hosted/jm_hosted/routers/judgment.py](../jm_hosted/routers/judgment.py)
- [hosted/jm_hosted/routers/score.py](../jm_hosted/routers/score.py)
- [hosted/jm_hosted/routers/spaces.py](../jm_hosted/routers/spaces.py)
- [hosted/jm_hosted/routers/verify.py](../jm_hosted/routers/verify.py)
- [hosted/jm_hosted/scoring/counterfactual.py](../jm_hosted/scoring/counterfactual.py)
- [hosted/jm_hosted/scoring/counterfactual_result.py](../jm_hosted/scoring/counterfactual_result.py)
- [hosted/jm_hosted/scoring/graduation.py](../jm_hosted/scoring/graduation.py)
- [hosted/jm_hosted/scoring/transfer.py](../jm_hosted/scoring/transfer.py)
- [hosted/jm_hosted/storage/flows.py](../jm_hosted/storage/flows.py)
- [hosted/jm_hosted/storage/postgres.py](../jm_hosted/storage/postgres.py)
- [hosted/jm_hosted/worker.py](../jm_hosted/worker.py)
- [hosted/migrations/versions/030_connectors.py](../migrations/versions/030_connectors.py)
- [hosted/migrations/versions/031_feedback.py](../migrations/versions/031_feedback.py)
- [hosted/migrations/versions/032_regime.py](../migrations/versions/032_regime.py)
- [hosted/migrations/versions/033_judgment_capital_graduation.py](../migrations/versions/033_judgment_capital_graduation.py)
- [hosted/migrations/versions/034_cross_domain_transfer.py](../migrations/versions/034_cross_domain_transfer.py)
- [hosted/tests/p3_helpers.py](../tests/p3_helpers.py)
- [hosted/tests/test_counterfactual.py](../tests/test_counterfactual.py)
- [hosted/tests/test_events.py](../tests/test_events.py)
- [hosted/tests/test_graduation.py](../tests/test_graduation.py)
- [hosted/tests/test_hosted_operations.py](../tests/test_hosted_operations.py)
- [hosted/tests/test_judgment_capital.py](../tests/test_judgment_capital.py)
- [hosted/tests/test_mcp_server.py](../tests/test_mcp_server.py)
- [hosted/tests/test_operations.py](../tests/test_operations.py)
- [hosted/tests/test_transfer.py](../tests/test_transfer.py)
- [sdk/src/jm_sdk/_http.py](../../sdk/src/jm_sdk/_http.py)
- [sdk/src/jm_sdk/client.py](../../sdk/src/jm_sdk/client.py)
- [sdk/tests/test_client.py](../../sdk/tests/test_client.py)
