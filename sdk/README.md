# jm-sdk

Python package for the jm-service hosted API. The hosted wire contract is documented in [the API reference](../hosted/docs/api.md).

## Install

From the `jm-service` directory:

```bash
python -m pip install -e ./sdk
```

Set a scorer or owner API key and the URL of your hosted deployment:

```bash
export JM_API_KEY="<api-key>"
export JM_BASE_URL="https://<your-hosted-api>"
```

## Quickstart

Create a space, then score a case. Supply an idempotency key so the same request can be retried after a lost response.

```python
from uuid import uuid4

from jm_sdk import JMClient

with JMClient() as client:
    space = client.create_space(
        name="triage",
        categories=["support"],
        actions=["respond", "escalate"],
        factors=["urgency"],
        oracle_policy="support_outcome_v1",
    )
    retry_key = str(uuid4())
    score = client.score(
        space_id=space.id,
        reference={"reference_id": "case_123", "reference_tags": ["pilot"]},
        category="support",
        factors={"urgency": 0.8},
        idempotency_key=retry_key,
    )
    print(score.receipt_id, score.action, score.tier)
```

The reference ID and up to five tags are opaque identifiers: use only letters, digits, `_`, and `-`, with at most 64 characters each. Factor values must be between 0 and 1. Space configuration names must match the names used in scoring. The returned action is a recommendation; the returned tier indicates the gate's current autonomy level.

## API reference and SDK surface

The hosted API publishes interactive [Swagger UI](https://dlj.dakshineshwari.net/jm/jm/docs),
[ReDoc](https://dlj.dakshineshwari.net/jm/jm/redoc), and the raw
[OpenAPI document](https://dlj.dakshineshwari.net/jm/jm/openapi.json).
The SDK methods added after the original v1.0 surface are grouped below:

- `send_event(payload, idempotency_key=...)` — submit a normalized webhook/event payload.
- `create_dream_rule`, `list_dream_rules`, `run_dream`, `list_dream_runs`, `set_dream_schedule`, `toggle_dream_schedule` — configure and run Dream enrichment.
- `create_entity`, `list_entities`, `get_entity`, `update_entity`, `delete_entity`, `batch_entities` — manage tenant-scoped entities.
- `entity_timeline`, `create_entity_link`, `list_entity_links`, `page_entity_links`, `delete_entity_link` — inspect temporal history and entity relationships.
- `put_entity_map`, `get_entity_map`, `create_entity_config`, `get_entity_config` — configure entity factor maps and scoring behavior.
- `judgment_capital`, `graduation`, `graduation_export` — inspect institutional judgment value and graduation history.
- `counterfactual`, `counterfactual_compare` — run read-only policy trials against historical decisions.
- `feedback`, `implicit_feedback`, `feedback_stats`, `feedback_config` — submit corrections and inspect preference learning.
- `validate_transfer`, `apply_transfer`, `transfer_history`, `revert_transfer` — validate, apply, audit, and safely revert cross-space learning transfer.
- `regimes`, `resolve_regime`, `qualification_status` — inspect and resolve regime shifts and qualification.
- `timeline`, `entity_validity`, `space_diff` — query temporal changes and relationship validity.
- `jev`, `gate`, `usage` — retrieve judgment-evidence value, gate state, and usage information.

Dream enrichment is available through `create_dream_rule`, `run_dream`,
`set_dream_schedule`, and `toggle_dream_schedule`. Manual runs are available
on Free; scheduled runs require Pro or Scale and return a durable run handle.

Generic webhook events are available with `client.send_event(payload)`.  For
Claude Desktop or another MCP-compatible agent, install the optional MCP
dependencies (`pip install graph-attention-engine[mcp]`) and add this server
entry:

```json
{"mcpServers":{"jm":{"command":"python","args":["-m","jm_sdk.mcp"],"env":{"JM_API_KEY":"...","JM_BASE_URL":"https://dlj.dakshineshwari.net/jm"}}}}
```

## Verification

To submit an observed outcome, call `client.verify(space_id, receipt_id, evidence_id, observed_at, executed_action, signed_evidence=...)`. Use a verifier or owner key. `observed_at` must be a timezone-aware `datetime`. A final result is `CONFIRM` or `OVERRIDE`; pending, review, immature, and ambiguous evidence yields `NO_LABEL`. Retry the same observation unchanged. A later observation after `NO_LABEL` needs a new evidence ID.

**Production verification requires `signed_evidence`.** The customer-side oracle adapter signs the receipt-bound claims with Ed25519; the hosted service verifies them against the configured tenant, policy, and key ID. Sandbox pilots can use an operator-managed evidence fixture to verify without a signature. See [signed outcome and sandbox fixture instructions](../hosted/docs/api.md#verify-a-signed-outcome) for the exact fields, canonical signing format, and deployment configuration. Scoring itself does not require signed evidence.

## Errors and retries

The client raises `JMAuthError` for `401`, `JMQuotaError` for `402`, `JMForbiddenError` for `403`, `JMConflictError` for `409`, `JMValidationError` for `422`, and `JMRateLimitError` for `429`. A `429` may include `Retry-After`. Reuse the same UUID idempotency key when retrying a score; a different body with that key returns `409`.
