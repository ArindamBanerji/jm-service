# jm-service API reference

All `/v1` routes use `Authorization: Bearer <api-key>` except tenant provisioning, public authentication routes, and the signed Paddle callback. `POST /register` is public and returns a new Free tenant's owner key once; behind the combined app its path is `/jm/register`. Keys have `owner`, `scorer`, or `verifier` roles. The owner can manage spaces and webhooks; scorer keys can score; verifier keys can verify. Free, Starter, Pro, Business and Enterprise have the five-tier subscription structure with decision and space limits.

The email supplied to `/register` is not verified. Treat it as an unverified account identifier; use the existing email-delivery registration flow when proof of mailbox ownership is required. The five-attempt hourly limit is per application process.

| Method | Path | Request → response | Access |
|---|---|---|---|
| POST | `/register` | email → owner `api_key`, tenant ID, Free limits | public; 5 attempts/IP/hour per process |
| POST | `/v1/tenants` | `TenantCreate` → `TenantCreated` | operator provisioning |
| POST | `/v1/spaces` | `SpaceCreate` → `Space` | owner |
| DELETE | `/v1/spaces/{space_id}` | 204 on success, 404 for a deleted or foreign space | owner |
| GET | `/v1/spaces` | `limit` → `SpacePage` | all authenticated |
| POST | `/v1/spaces/{space_id}/score` | `ScoreIn` + `Idempotency-Key` → `Score` | scorer/owner; quota applies |
| POST | `/v1/spaces/{space_id}/verify` | `VerifyIn` → `Verification` | verifier/owner |
| GET | `/v1/spaces/{space_id}/gate` | — → `GateView` | all authenticated |
| GET | `/v1/spaces/{space_id}/jev` | — → `Jev` | Starter+ owner |
| GET | `/v1/spaces/{space_id}/jev/report` | — → aggregate `Jev` | Starter+ authenticated |
| GET | `/v1/spaces/{space_id}/ledger` | `limit=1..100`, optional cursor → `LedgerPage` | full analytics owner |
| POST | `/v1/compat/systemone` | `CompatIn` + `Idempotency-Key` → `CompatOut` | authenticated; score quota |
| GET | `/v1/usage` | — → `Usage` | all authenticated |
| GET | `/v1/tenants/{tenant_id}/usage` | — → plan, decisions used/limit, spaces used/limit, reset time | owner |
| POST | `/v1/tenants/{tenant_id}/plan` | `plan` is `free`, `starter`, `pro`, or `business` → pending plan | owner |
| POST | `/v1/tenants/{tenant_id}/checkout` | — → Paddle checkout URL | owner; approved paid plan |
| POST | `/v1/spaces/{space_id}/webhooks` | `HookIn` → `HookCreated` | full analytics owner |
| GET | `/v1/spaces/{space_id}/webhooks` | `PageQuery` → `HookPage` | full analytics owner |
| PATCH | `/v1/spaces/{space_id}/webhooks/{hook_id}` | `HookPatch` → `Hook` | full analytics owner |
| DELETE | `/v1/spaces/{space_id}/webhooks/{hook_id}` | — → inactive `Hook` | full analytics owner |
| POST | `/v1/billing/events` | raw signed Paddle event → 200 | `Paddle-Signature` |
| GET | `/health` | — → `Health` | public readiness |

`ScoreIn` carries a bounded opaque `reference`, configured category, and named normalized factors. `Score` records the live action and ranked alternatives.

### Verify an outcome

Spaces use `evidence_policy: "reported"` by default. With this policy, omit `signed_evidence` to report that `executed_action` succeeded; the server records `evidence_source: "reported"`, and these final labels count toward the gate and learning. To require signatures, create the space with `evidence_policy: "attested_only"`; an unsigned verify then returns `422`. A supplied signature is always checked, including in reported spaces. `Verification` includes the server-assigned `evidence_source`, and each gate category includes `evidence_basis`, `reported_count`, and `attested_count` for final labels in the current 100-score window.

For an unsigned report, submit `receipt_id`, a new `evidence_id`, an aware `observed_at`, and `executed_action`. The reported action must belong to the space. An exact retry returns HTTP 200 with the saved result and applies learning once. A conflicting final verification returns HTTP 409.

An explicit expert correction at `POST /v1/spaces/{id}/feedback` returns HTTP 200 on acceptance. Repeating a correction for the same receipt and action returns HTTP 409 and leaves the event count unchanged. A subsequent correction to a different valid action creates a new preference event, including when an expert changes back to the originally scored action.

#### Signed evidence

The customer-side adapter evaluates the space's oracle policy and signs the resulting observation. Set `JM_EVIDENCE_PUBLIC_KEYS` on each API replica to a JSON object of the form `{"<tenant_id>":{"<oracle_policy>":{"<key_id>":"<64 hex digits>"}}}`. Each value encodes the adapter's raw 32-byte Ed25519 public key. Use separate key pairs for independent tenants and separate keys and storage for sandbox deployments. The adapter keeps its private key. During rotation, publish both key IDs for the period in which callers may retry old envelopes.

The verifier submits `receipt_id`, `evidence_id`, `observed_at`, `executed_action`, and a `signed_evidence` object containing `key_id`, `state`, `successful_action`, and `signature`. The usual optional `factors` field applies to ZDR verification. Use an opaque evidence ID per snapshot. Each signature covers the following exact fields. This Python example runs in the adapter, with an aware observation time, UUID objects, and the reference ID from the score request.

```python
import json
from datetime import timezone

claims = {
    "protocol": "jm-evidence-v1",
    "tenant_id": str(tenant_id),
    "space_id": str(space_id),
    "receipt_id": str(receipt_id),
    "reference_id": reference_id,
    "oracle_policy": oracle_policy,
    "key_id": key_id,
    "evidence_id": evidence_id,
    "observed_at": observed_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
    "executed_action": executed_action,
    "state": state,
    "successful_action": successful_action,
}
message = json.dumps(claims, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
body = {k: claims[k] for k in ("receipt_id", "evidence_id", "observed_at", "executed_action")}
body["signed_evidence"] = {
    "key_id": key_id, "state": state, "successful_action": successful_action,
    "signature": private_key.sign(message).hex(),
}
```

A `success` observation must name the successful executed action. Verification returns `CONFIRM` for the recommended action or `OVERRIDE` for another configured action. The `pending`, `review`, `immature`, and `ambiguous` states use `successful_action: null` and yield `NO_LABEL`. The observation time must fall between scoring and verification. Retry the same request to retrieve its recorded result. After `NO_LABEL`, submit a later snapshot with a new evidence ID. Contradictory replays and second final judgments return `409`.

`attested_only` spaces require signed evidence in every environment. Invalid signatures and unknown key IDs return `422`; an unconfigured tenant/policy or unusable configured key returns `503`. Requests carrying a signature always verify it.

### Verify a sandbox pilot fixture

Set `JM_ENV=sandbox` and `JM_SANDBOX_EVIDENCE_FILE` to the path of an operator-managed JSON file on each sandbox API replica. Give the service read access and reserve write access for the operator. After the pilot scores a case, publish a record using the actual tenant, space, receipt, reference, and configured policy. The file is a UTF-8 JSON array. For example, the following record attests that the executed action `wait` succeeded.

```json
[
  {
    "tenant_id": "04124095-c895-44bf-a626-ced43306f25d",
    "space_id": "de44defc-5553-4ad8-af22-dd92923792ed",
    "receipt_id": "1642925c-11c3-4792-890f-070d69ed9241",
    "reference_id": "pilot_case",
    "oracle_policy": "fixture",
    "evidence_id": "snapshot_2",
    "observed_at": "2026-12-04T17:04:21.123456Z",
    "executed_action": "wait",
    "state": "success",
    "successful_action": "wait"
  }
]
```

Give the pilot the evidence ID and observation time. Using a verifier or owner bearer key, the pilot sends this JSON to `POST /v1/spaces/de44defc-5553-4ad8-af22-dd92923792ed/verify`:

```json
{
  "receipt_id": "1642925c-11c3-4792-890f-070d69ed9241",
  "evidence_id": "snapshot_2",
  "observed_at": "2026-12-04T17:04:21.123456Z",
  "executed_action": "wait"
}
```

The verifier reads the file on each unsigned sandbox verification. Publish changes by atomically replacing the file and retain prior snapshots for retries. A missing scoped record returns `404`. A conflicting action or time returns `422`. An unreadable or malformed file, duplicate matching records, or an inconsistent fixture outcome returns `503`. Production ignores the file setting. Local test harnesses in development or an unconfigured sandbox can still preload process-local snapshots.

### Scoring and pagination

Scores and compat calls require one stable UUID `Idempotency-Key` across retries. A conflicting reuse is `409`. Monthly decision limits are 10,000 on Free, 50,000 on Starter ($49/month), 200,000 on Pro ($149/month), and 500,000 on Business ($399/month). Enterprise is unlimited by default. Active space limits per tenant are 1, 5, 15, 25 and unlimited respectively. At capacity a new space returns `409`. An exact replay of an active configuration returns the existing space. Deleting a space releases its name and slot immediately, disables its webhooks, and retains prior decisions, usage and audit history. Recreating the same name returns a new ID. Decisions over the monthly cap return `429` with `error: decision_limit_reached`, plan, limit, and upgrade URL. All API keys for a tenant share one UTC minute budget. Free, Starter, Pro, Business and Enterprise allow 10, 100, 1,000, 5,000 and 5,000 requests per minute respectively. A rate-limit `429` includes `Retry-After`.

Ledger cursors are opaque base64/HMAC tokens bound to tenant, space, filters, last sort key, and an upper watermark. Results sort ascending by `(at,event_id,kind)`. The default limit is 50 and the maximum is 100. For ZDR decisions, `factors` is omitted from ledger JSON rather than returned as `null`.

Webhook signing uses the raw JSON body and headers:

```text
X-JM-Event-ID: <stable delivery UUID>
X-JM-Timestamp: <UTC ISO-8601 timestamp>
X-JM-Signature: sha256=<hex HMAC-SHA256(secret, timestamp + "." + raw-body)>
```

Creation returns `signing_secret` once. Lists and updates never return it. Destinations must be HTTPS and resolve only to public addresses. Delivery retries are 1m, 5m, 30m, 2h and 12h, then dead-lettered.

Errors use standard JSON `detail` except the decision-cap `429` body described above: `400` malformed cursor/request, `401` missing or invalid key, `402` past-due billing, `403` role/feature denied, `404` absent or foreign resource, `409` contradictory replay, `422` typed validation, `429` decision cap or rate limit, and `503` unavailable dependency or readiness failure.


### Operational bounds

Owners can deactivate webhooks after a downgrade or past-due notice. A space can have 100 active hooks. The space and webhook lists return a continuation in `next_cursor`. Pass it as `cursor` to read the next page.

The log drain accepts up to 500 rows and 1 MiB per request. Messages accept up to 16,384 characters. The stored metadata retains the source timestamp, service and deployment ID. A deployment with private ingress can admit the drain at its network boundary. On a shared public listener configure `JM_LOG_DRAIN_TOKEN` and supply its value in `X-JM-Drain-Token`. The drain verifies that header before reading the body. Operator log queries default to the preceding 24 hours and accept a time range of up to seven days. Results include the first 4,096 message characters. To continue a page, pass the last row's ID as `before_id` with the same filters and time bounds.

A paid checkout in progress returns `409` while its provider outcome is uncertain. After a confirmed checkout, a repeat request returns the existing link. Withdrawing a checkout cancels the issued transaction before clearing the local intent. For an active subscription, a Free request schedules cancellation with the provider. The signed cancellation event switches local entitlement to Free.
