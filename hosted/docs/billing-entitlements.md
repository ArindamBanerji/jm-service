# Subscription entitlements

| Allowance or feature | Free | Starter | Pro | Business | Enterprise |
|---|---:|---:|---:|---:|---:|
| Price / month | $0 | $49 | $149 | $399 | Custom |
| Decisions per month | 10,000 | 50,000 | 200,000 | 500,000 | Unlimited |
| Active spaces | 1 | 5 | 15 | 25 | Unlimited |
| Entity Memory per space | Disabled | Disabled | 100 subjects | Unlimited | Unlimited |
| Chaining | Disabled | Enabled | Enabled | Enabled | Enabled |
| Policy routing | Disabled | Disabled | Enabled | Enabled | Enabled |
| Cohort monitoring | Disabled | Disabled | One rule | Unlimited | Unlimited |
| Drift, transfer, scavenging and GLVQ | Disabled | Disabled | Disabled | Enabled | Enabled |
| Expertise scans per month | 0 | 5 | 100 | 100 | Unlimited |
| CSV export | Disabled | Enabled | Enabled | Enabled | Enabled |
| Webhooks | Disabled | Disabled | Disabled | Enabled | Enabled |
| SSO, custom retention and dedicated support | Disabled | Disabled | Disabled | Disabled | Enabled |

Monthly decision and scan allowances use UTC calendar months. The API reports the start date and the exclusive end date. Verification of an existing decision remains available at the scoring limit. Pro Entity Memory counts distinct scored subjects per active space, including subjects awaiting their first outcome.

Enterprise has unlimited decisions, spaces and scans by default. To provision a custom contract, set `JM_ENTERPRISE_LIMITS` to a JSON object keyed by tenant UUID. Each entry can contain positive integer `decision_limit`, `max_spaces` and `scans_limit` fields. Omitted limits are unlimited.

Set `PADDLE_FREE_PRICE_ID`, `PADDLE_STARTER_PRICE_ID`, `PADDLE_PRO_PRICE_ID`, `PADDLE_BUSINESS_PRICE_ID` and `PADDLE_ENTERPRISE_PRICE_ID` to the catalog prices for the five tiers. Set them to distinct recurring prices in the same Paddle environment as `PADDLE_API_KEY` and `PADDLE_WEBHOOK_SECRET`. Set `PADDLE_ENVIRONMENT=sandbox` or `PADDLE_SANDBOX=true` for sandbox checkout. An explicit `PADDLE_ENVIRONMENT` takes precedence. Signed Paddle subscription events activate plan changes.

Owners can export retained decisions and observations through `GET /v1/spaces/{space_id}/export?format=csv` on Starter or above. Each row pairs a decision with one observation, or a null outcome for an unverified decision. Zero-retention spaces export only retained fields.
