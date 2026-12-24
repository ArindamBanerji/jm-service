# JM v3.8 release sweep

The original Railway revision was `24021af`. Production received the two-file rate-limit exemption fix at `e371c6a`. The drift UI, documentation, scorer and screenshot changes are in the working tree.

## Production findings

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P0 | The authenticated TB-1 key returned HTTP 200 for usage but failed exemption preflight. The active and current Railway settings were identical. The configured prefix omitted the issued key's `jm_sk_` marker. | The shared predicate matches bare prefixes against the key body and fully qualified entries against the full key. It compares every character of the configured prefix, case-sensitively. Eight regression cases cover both formats, legacy keys, whitespace, mismatches, and a marker without a key body. The ordinary key still encounters the quotas in the two-mount integration tests. |

Railway preflight verified the production commit, the active deployment's existing exemption and the existing dedicated key. All **80 production TB-1 tests passed in 250.79 seconds**. Post-suite health returned HTTP 200. The fast-mode suite left its one shared test space for the next run's cleanup. No Railway variables or keys were changed.

## Working-tree findings

| Priority | Finding | Change |
| --- | --- | --- |
| P1 | A category scorer switch changed the database revision independently of the authenticated checkpoint. Subsequent durable scoring could fail. Category overrides also lost trained prototypes between requests. | Serialize config updates against the current row, retain the checkpoint revision and persist learned per-category prototypes with the checkpoint. Exercise switching, verification, another request and an unaffected category using the durable API. |
| P1 | Verify reconstructed the whole drift report inline. Restart reconstruction converted fractional quality into a binary verdict and a global cutoff could drop an inactive tenant's history. | Append observations to a bounded deque. Restore the two windows and history lookback per space, in observation order, using recorded quality when available. Older receipts use verdicts. Compute reports on demand. |
| P1 | A passive request for a paid cohort feature opened an upgrade dialog in the middle of free-tier onboarding. | Gate the background notification request on the workspace plan. Keep the notification control available for older usage responses that omit the plan. |
| P1 | The expert demo's prior consumed actual walkthrough cases. The first visitor could see a verified result and have no Score button. | Use separate reference IDs, receipt state and verification history for the 20 prior examples, including three verified outcomes. Keep their effects in the same scorer. |
| P1 | Quickstart and API reference examples used unmounted paths or omitted score idempotency. Standalone authentication intercepted the public developer guides. | Correct the guide links, mounted paths, relevant tier labels, callback import and score headers. Scope unauthenticated static access to the four known documentation files on GET/HEAD. |
| P2 | API tables could overflow the page. Some dark-mode notes had light backgrounds. Initial demo captures showed controls before results arrived. | Constrain the table viewport, reuse dark theme colors, drive the fixture interactions and wait for rendered data. The product and demo capture runs use disposable loopback tenants. |
| P2 | The demo formatted a contributor proportion as currency and the slope of monthly verified counts as a percentage. | Display knowledge at risk as a percentage and growth in monthly verifications. Label the two monetary estimates as modeled. |

## Architecture checks

- The two applications expose the same 201 JM versioned method/path pairs after normalizing the combined application's `/jm` prefix. They share admission, replay, telemetry and the hosted lifespan. The combined application adds its DLJ dispatcher, logging and CORS handling. Swagger exposure also differs between entry points.
- Alembic has one head, `056_merge_heads`. Revision 052 has two descendants. Revision 053 adds entity windows, while 054 adds entitlements and 055 adds gold labels. Revision 056 joins 053 and 055.
- Entity memory uses count, quality sum and squared sum with default κ = 5. Both scoring paths add the offset to the leading score and clamp it to the unit interval. Entity memory adds no factor dimension. The step-change detector compares two 50-outcome windows. Reset requires explicit confirmation and records the previous state and actor.
- The quality detector uses 1,000 observations per window and ten add-one-smoothed bins. The UI uses the report and history endpoints, distinguishes PSI above 0.10 and 0.25, and shows category/entity alerts separately from the aggregate alert. The HF demo labels its 94% to 76% illustration as seeded data.
- The modality heuristic uses bounded, deterministic centroid-distance silhouette estimates. The switch recommendation requires at least four modes and accuracy below 0.80. The embedding module explicitly marks its 768-dimensional vectors as simulated.
- The Starter feature gate includes entity memory, chains, policy routing, cohorts, scavenging, uncertainty ordering and CSV. Pro adds drift, transfer and JSON. Scale aliases Pro. Billing exposes checkout and usage, and returns HTTP 429 when the applicable decision allowance is exhausted.
- Static inspection of the hosted runtime and combined entry point found two composed SQL statements, both using fixed database-dialect expressions in migrations. The scan found no key-shaped literals or unreachable statements following unconditional returns in the same block. The seven stdout calls belong to operational commands and score tracing. This records the scope of the inspection, not a security certification.

## Screenshot evidence

The screenshot directory is [jm-frontend/artifacts/v38-sweep](../jm-frontend/artifacts/v38-sweep/). The matrix includes 38 views at 375, 768 and 1440 pixels in both themes, for **228 PNGs**. Each view was rendered by Chromium. The chart, billing and learning examples use seeded data. The initial empty recipient and absence of transfer history are intentional before a transfer. Review included checking dimensions, pixel variation, page-level overflow and rendered contact sheets.

## Verification

| Check | Result |
| --- | --- |
| Production TB-1, existing exempt key | 80 passed |
| Focused exemption and mount checks | 46 passed |
| Full hosted regression using disposable local PostgreSQL | 2,011 passed, 0 failed assertions, 23 fixture setup errors, 1 intentional skip. All 23 errors came from the chaining browser fixture expecting three spaces while the demo temporarily created four. After the fix, the entire chaining module passed 26/26. Across both runs, 2,034 of the original 2,035 tests passed and one delegated DLJ recovery check was skipped. |
| Product Playwright suite | 141 passed. After the final feature-access guard, all 28 space-detail and drift tests also passed. |
| Demo browser suite | 144 passed |
| Legacy JM integration suite | 31 passed with a provisioned local withdrawal journal and migrated local database |
| Native and hosted scorer, modality and drift regressions | 68 passed. The drift suite subsequently passed all 18 tests including a new startup reconstruction test. |
| Type checks and frontend build | mypy passed on 115 Python files. TypeScript and the Vite production build passed. |

The drift restart regression writes signed fractional outcomes in two tenants and checks per-space retention and chronological order after reconstruction. A category present on only one side of a comparison no longer raises a drop alert. Live drift windows belong to the serving process. With multiple workers, a worker sees its own new verifications until its next reconstruction from the database.
