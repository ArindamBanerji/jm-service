# JM Timing Skew Audit v1

Date 2026-12-19

Audited tree `origin/main` at commits `205bc84` and `937425e`. The diagnostic worktree was not used as the production audit target because it predates those two fixes. The audit covered every Python file under `hosted/jm_hosted`, `combined_app.py`, the authentication middleware, and the erasure fence.

## Summary

- Timestamp comparison sites found: **76 logical expressions**.
- SAFE: **73**.
- VULNERABLE: **2**.
- REVIEW: **1**.
- `datetime.now(...)` calls audited: **108**.
- `utcnow` calls: **0**.
- `observed_at` and `scored_at` references: **82**.

The two vulnerable sites are:

1. `hosted/jm_hosted/storage/flows.py:630` retains a debug-only `payload.observed_at <= now` comparison. It does not affect the verify decision, but it can report a false future result under client/server skew.
2. `hosted/jm_hosted/connectors/google_calendar.py:308` classifies a provider event with `end <= self.clock()`. The Calendar timestamp and the JM server clock come from different clock sources.

The three verification decisions fixed by `205bc84` and `937425e` are safe in the audited tree. The durable verify path and in-memory verify path keep only `payload.observed_at >= decision.scored_at`. `adjudicate()` keeps only `evidence.observed_at >= decision.scored_at`.

The one review site is `hosted/jm_hosted/scoring/transfer.py:49`. The public transfer request does not accept a transfer timestamp and the current routes generate it with `datetime.now(timezone.utc)`. The lower-level helper accepts an optional timestamp in an internal options mapping, so future callers could introduce a different clock source.

## Pre-check counts

```text
datetime.now or utcnow       108
<= now, >= now, < now, ...    17
observed_at or scored_at      82
utcnow                         0
```

The `17` now-pattern matches include diagnostic expressions and timestamp parameters in addition to active comparisons. The detailed inventory below distinguishes actual comparisons from timestamp construction.

## Detailed findings

Repeated expressions with the same source-clock property are grouped in one row. The `Sites` column counts each logical expression separately.

### Verification and evidence

| Sites | File and line | Code context | Classification and reasoning |
|---:|---|---|---|
| 1 | `hosted/jm_hosted/storage/flows.py:629` | `eq={evidence.observed_at == payload.observed_at}` | SAFE. The evidence resolver binds reported evidence to the payload and signed evidence normalizes the same instant. This checks identity of the trusted evidence timestamp and payload timestamp. |
| 1 | `hosted/jm_hosted/storage/flows.py:630` | `scored_le={decision.scored_at <= payload.observed_at}` | SAFE. This is an ordering diagnostic between the stored decision time and the client observation time. |
| 1 | `hosted/jm_hosted/storage/flows.py:630` | `le_now={payload.observed_at <= now}` | **VULNERABLE, diagnostic only.** This compares a client-generated timestamp with server `now`. It can report `False` during harmless clock skew. It does not participate in validation. Remove this field or label it as a skew diagnostic in a follow-up fix. |
| 1 | `hosted/jm_hosted/storage/flows.py:632` | `evidence.observed_at != payload.observed_at or payload.observed_at < decision.scored_at` | SAFE. The first comparison verifies trusted evidence identity. The second is temporal ordering only. The former future upper-bound check was removed by `205bc84`. |
| 2 | `hosted/jm_hosted/routers/verify.py:55,57` | `evidence.observed_at != payload.observed_at` and `payload.observed_at < decision.scored_at` | SAFE. The in-memory path uses the same evidence identity check and lower-bound ordering as the durable path. |
| 1 | `hosted/jm_hosted/scoring/oracle.py:50` | `if evidence.observed_at < decision.scored_at:` | SAFE. Both values describe the same receipt and the check enforces ordering. The `now` parameter remains accepted for compatibility but is no longer used for a clock-bound decision. |
| 1 | `hosted/jm_hosted/scoring/evidence.py:108` | `if payload.observed_at > datetime.now(timezone.utc) + timedelta(hours=24):` | SAFE by contract. This is the intentionally generous 24-hour future guard. It is a sanity bound for malformed or wildly future input, not an exact current-time admission check. The verify decision no longer uses the server clock as the upper bound. |

### Server-owned lifecycle, scheduler, rate, cache, and expiry checks

| Sites | File and lines | Code context | Classification and reasoning |
|---:|---|---|---|
| 8 | `hosted/jm_hosted/worker.py:71,87,100,134,177,268,286-287,334` | `next_attempt_at <= now`, `next_run_at <= now`, `lease_until <= current`, and related cleanup predicates | SAFE. Billing retries, dream schedules, leases, webhook due rows, and log cleanup use server-created database timestamps against one worker clock. |
| 1 | `hosted/jm_hosted/logging_handler.py:98` | `received_at < cutoff` | SAFE. The log timestamp and the 30-day cutoff are server-owned. |
| 6 | `hosted/jm_hosted/propagation/worker.py:24,30,60,91,105,136` | `due_at <= now` and lease predicates | SAFE. Work due times and leases are created by JM and compared with the worker's server clock. |
| 1 | `hosted/jm_hosted/storage/entity_cache.py:95` | `now - entry.inserted_at >= self.ttl_seconds` | SAFE. `inserted_at` is created by the same cache clock. The cache clock is injectable for tests and is not a caller timestamp. |
| 2 | `hosted/jm_hosted/storage/postgres.py:230,246` | `revoked_at >= cutoff` and `minute > cutoff` | SAFE. Recovery-key revocation and registration rate windows use server-created values with a server-created cutoff. |
| 1 | `hosted/jm_hosted/storage/flows.py:573` | `billing_accounts.c.effective_at <= now` | SAFE. Billing plan effectiveness and the request clock are server-owned. |
| 6 | `hosted/jm_hosted/storage/entity_dream.py:167-168,174,192,244,254` | `lease_until <= current`, `next_due_at <= current`, and lease ownership checks | SAFE. Dream run and slot timestamps are server-generated and are compared within one worker/request clock domain. |
| 4 | `hosted/jm_hosted/events/inbox.py:64,72,91,168` | `admitted_at > now - ...` and `min(admitted_at) <= now - ...` | SAFE. Event admission times are persisted by JM. These are deduplication, rate-window, and due-work policies based on server time. |
| 1 | `hosted/jm_hosted/routers/auth.py:115` | `if expiry <= now` | SAFE. Recovery token expiry is generated and stored by JM. The comparison is server-to-server. |
| 3 | `hosted/jm_hosted/connectors/hubspot.py:245`, `google_calendar.py:243`, `slack.py:295` | `now - stamp < timedelta(...)` | SAFE. Connector rate windows contain timestamps recorded by the same connector process clock. |
| 3 | `hosted/jm_hosted/routers/events.py:45,53,177` | idempotency, in-memory rate, and persisted recent-event windows | SAFE. Created and received times are server-owned. The public event payload timestamp is not used for these windows. |
| 1 | `hosted/jm_hosted/routers/counterfactual.py:47` | `now - queue[0] >= timedelta(minutes=1)` | SAFE. The queue timestamps are created by the server and the limiter uses one process clock. |
| 1 | `hosted/jm_hosted/routers/register.py:45` | `now - value < _WINDOW_SECONDS` | SAFE. This uses `time.monotonic()`, not wall-clock timestamps. It cannot be affected by client clock skew. |
| 1 | `hosted/jm_hosted/routers/admin.py:121` | `received_at < cutoff` | SAFE. The cleanup cutoff and log receipt times are server-owned. |
| 1 | `hosted/jm_hosted/routers/ledger.py:110` | `tuple_(*order) <= end` | SAFE. The upper bound is a signed server-issued ledger cursor, and the rows are ordered database timestamps. |
| 2 | `hosted/jm_hosted/storage/erasure.py:195,266` | `requested_at > stamp` and equal-timestamp cursor ordering | SAFE. The cursor is read from the erasure journal itself. Purge ordering does not compare a client time with server `now`. |

This section contains 43 sites.

### Provider-source ordering and cursors

| Sites | File and lines | Code context | Classification and reasoning |
|---:|---|---|---|
| 1 | `hosted/jm_hosted/connectors/google_calendar.py:272` | `if end < start:` | SAFE. Both values are timestamps from the same Calendar event. |
| 2 | `hosted/jm_hosted/connectors/slack.py:150,314` | message timestamp compared with newest message or cursor timestamp | SAFE. Both values are Slack source timestamps. They are used for incremental provider pagination, not server freshness. |
| 1 | `hosted/jm_hosted/billing/paddle.py:203` | `billing_watermarks.c.occurred_at < occurred` | SAFE. The watermark and incoming `occurred` timestamp are from the same Paddle event stream. This is source ordering, not a server-now check. |

This section contains 4 sites.

### Cross-clock vulnerability

| Sites | File and line | Code context | Classification and reasoning |
|---:|---|---|---|
| 1 | `hosted/jm_hosted/connectors/google_calendar.py:308` | `return "meeting_completed" if end <= self.clock() else "meeting_scheduled"` | **VULNERABLE.** `end` comes from Google Calendar and `self.clock()` defaults to JM's wall clock. A provider/server clock offset can classify an event incorrectly near its end time. The follow-up fix should add an explicit skew tolerance or use provider status semantics. No production code was changed in this audit. |

### Transfer and conservation boundaries

| Sites | File and line | Code context | Classification and reasoning |
|---:|---|---|---|
| 1 | `hosted/jm_hosted/storage/flows.py:184` | `issued_scope.append(c.scored_at > boundary)` | SAFE. `boundary` comes from persisted transfer history. Current transfer routes create that timestamp with JM server time. |
| 1 | `hosted/jm_hosted/scoring/transfer.py:49` | `boundary is None or row.scored_at > boundary` | REVIEW. Current public routes do not accept a transfer timestamp, and `prepare_transfer()` defaults it to `datetime.now(timezone.utc)`. The lower-level options mapping accepts `transfer_timestamp`, so a future internal caller could inject a different clock source. Add an explicit invariant or validate the source if that helper becomes externally reachable. |

### Temporal query and judgment-capital windows

These are intentional query boundaries supplied by the caller. They select a requested interval and do not decide whether a current observation, token, lease, or event is valid. They are SAFE for this clock-skew audit, although the API should continue to parse them as timezone-aware values.

| Sites | File and lines | Code context | Classification and reasoning |
|---:|---|---|---|
| 12 | `hosted/jm_hosted/routers/temporal.py:72,77,88,91-92,137,139,145,154,158,167,171-172,177` | Timeline, diff, cursor, entity, relationship, decision, and regime window predicates | SAFE. The caller defines `from` and `to`. The service compares those explicit query bounds against persisted timestamps to answer the requested historical query. No comparison is made against server `now`. |
| 5 | `hosted/jm_hosted/routers/judgment.py:158,160,168,170,253` | Graduation window bounds and `scored_at > since` | SAFE. These are explicit report windows and decision-count queries. They do not gate admission or compare the client clock with current server time. |

This section contains 17 sites.

## Subsystem checks

### Feedback

`hosted/jm_hosted/routers/feedback.py` does not validate a client timestamp. Feedback events receive `created_at` from the server or the feedback engine. Queries order by that server-created value. No clock-skew vulnerability was found in feedback processing.

### Rate limiting

Registration uses `time.monotonic()`. In-memory event and counterfactual limits use server-created `datetime` values. PostgreSQL limits receive `datetime.now(timezone.utc)` from the authentication path and compare it with server-created rate-window rows. Connector limits use request timestamps recorded by the connector clock. No client-provided timestamp participates in a limit.

### Session and token expiry

Recovery tokens use `recovery_token_expires <= now`, where both the expiry and `now` are server-side. No session expiry or token check uses an observed client timestamp.

### Webhook delivery

Delivery due times and leases are server-created. The worker compares `due_at` and `lease_until` against a worker-side current time. Retry deadlines use the same clock domain. No webhook payload timestamp is used for retry admission.

### MCP tools

`hosted/jm_hosted/mcp_server.py` accepts or creates `observed_at`, then delegates verification. The only current-time sanity check is the explicit 24-hour guard in `scoring/evidence.py`. The verify decision itself uses the receipt's stored `scored_at` lower bound.

### Graduation and capital

Graduation and judgment-capital routes use explicit report windows and persisted ledger or decision timestamps. Threshold calculations use counts and accuracy, not wall-clock comparisons.

### Transfer

Current API routes create transfer timestamps on the server. The internal optional `transfer_timestamp` option is the single review item described above.

### Purge and erasure

Purge and entity-erasure journals use server-created `requested_at` values and database cursors. They have no expiry decision based on caller time. The erasure fence middleware performs no timestamp comparison.

### Idempotency

Event idempotency uses server-created insertion time and a 24-hour window. Score idempotency uses request keys and database state. No client timestamp controls idempotency expiry.

### Combined app and middleware

`combined_app.py` does not compare timestamps. The authentication middleware uses server time for usage snapshots and rate windows. The CORS middleware has no timing logic. `middleware/fence.py` reads the request body to identify an entity and does not parse or rewrite `observed_at`.

## Findings requiring follow-up

1. Remove or relabel the debug-only `payload.observed_at <= now` comparison in `storage/flows.py:630`. It is not a production admission check, but it is still a client/server clock comparison.
2. Fix Google Calendar event classification at `connectors/google_calendar.py:308` with a defined clock-skew policy. The current expression can misclassify events near their provider end time.
3. Keep `TransferPolicy.prepare_transfer()` internal or validate `transfer_timestamp` before using it as a scoring boundary.

No production code was changed during this audit. The audit document and session-state entry are the only intended changes.
