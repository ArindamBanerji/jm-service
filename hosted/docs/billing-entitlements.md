# Subscription entitlements

| Allowance or feature | Free | Starter | Pro | Enterprise |
|---|---:|---:|---:|---:|
| Decisions per month | 10,000 | 100,000 | 500,000 | Custom |
| Active spaces | 1 | 10 | 25 | Custom |
| Entity Memory per space | Disabled | 100 subjects | Unlimited | Unlimited |
| Chaining and policy routing | Disabled | Enabled | Enabled | Enabled |
| Cohort monitoring | Disabled | One active alert per space | Full | Full |
| Drift detection and expertise transfer | Disabled | Disabled | Enabled | Enabled |
| Expertise scans per month | 0 | 5 | 100 | Custom |
| Uncertainty-ranked queue | Disabled | Enabled | Enabled | Enabled |
| Decision and outcome export | Disabled | CSV | CSV and JSON | Full |

Monthly decision and scan allowances use UTC calendar months. The API reports the start date and the exclusive end date. Verification of an existing decision remains available at the scoring limit. Starter Entity Memory counts distinct scored subjects per active space, including subjects awaiting their first outcome.

Enterprise has unlimited decisions, spaces and scans by default. To provision a custom contract, set `JM_ENTERPRISE_LIMITS` to a JSON object keyed by tenant UUID. Each entry can contain positive integer `decision_limit`, `max_spaces` and `scans_limit` fields. Omitted limits are unlimited. Legacy Scale subscriptions retain their provider binding and receive Pro features.

Set `PADDLE_STARTER_PRICE_ID` and `PADDLE_PRO_PRICE_ID` to distinct recurring prices in the same Paddle environment as `PADDLE_API_KEY` and `PADDLE_WEBHOOK_SECRET`. Set `PADDLE_ENVIRONMENT=sandbox` or `PADDLE_SANDBOX=true` for sandbox checkout. An explicit `PADDLE_ENVIRONMENT` takes precedence. Signed Paddle subscription events activate plan changes.

Owners can export retained decisions and observations through `GET /v1/spaces/{space_id}/export?format=csv` on Starter or above. JSON is available on Pro and Enterprise. Each row pairs a decision with one observation, or a null outcome for an unverified decision. Zero-retention spaces export only retained fields.
