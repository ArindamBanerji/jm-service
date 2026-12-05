# Enterprise no-egress configuration

Deploy both apps with the matching `hosted/common` package from this checkout. Set `ENTERPRISE_NO_EGRESS=true` in the environment of every hosted JM API, JM worker and DLJ API replica. Restart the processes together when changing modes. This is a deployment-wide setting. The default is `false`. An unrecognized value raises a configuration error.

| Component | Behavior with the setting enabled |
| --- | --- |
| Hosted billing | Checkout and portal operations that require Paddle return HTTP 503. The worker can start without a Paddle key, process local event records and seal usage months. Provider submissions and reconciliation pause. |
| Hosted callbacks | Registration returns HTTP 503 before DNS resolution. The dispatcher leaves delivery attempts and leases untouched. |
| DLJ billing and mail | Checkout returns HTTP 503. Resend sends, including trial notices and email-based account flows, are unavailable even when credentials exist. Provision enterprise accounts locally. |
| DLJ callbacks | New or changed callback destinations are refused before DNS lookup. Delivery dispatch pauses before claiming work. |
| DLJ diagnostics | The app skips Sentry initialization even if a DSN is present. |
| DLJ browser | Serve the SPA from the DLJ API origin. Its response policy restricts scripts and connections to that origin and permits embedded images. A checkout return requires explicit permission from the same-origin API before it can load Paddle. |

DLJ production still requires `DATABASE_URL` pointing to PostgreSQL and `ADMIN_API_KEY`. It can start without Paddle, Resend or webhook secrets in this mode. Preserve existing encryption and annotator keys when changing an existing deployment. Keep the PostgreSQL service, deletion journals, application assets and log sinks inside the enterprise network. Apply the deployment's outbound network policy to the API and worker processes. For a separately hosted frontend, serve the same browser response headers as the DLJ API.

Hosted JM disables the external-asset Swagger and ReDoc pages in this mode. The local JSON schema remains available at `/openapi.json`. Use the following response headers for any documentation served by the ingress.

```http
Content-Security-Policy: default-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'
X-DNS-Prefetch-Control: off
```

Fetch `GET /v1/billing/checkout-config` from DLJ to verify the running deployment. It should return `{"enabled":false}` with `Cache-Control: no-store`. Inspect a DLJ browser document for `Content-Security-Policy` and `X-DNS-Prefetch-Control: off`.

Restarting with the setting disabled resumes queued work. Review pending callbacks and billing work before re-enabling it. Keep one replica of the full billing worker for Paddle batch reconciliation. Concurrent callback dispatchers can claim separate due deliveries.

Hosted callbacks use one initial attempt and up to five transient retries after 1 minute, 5 minutes, 30 minutes, 2 hours and 12 hours. Each send leases its own delivery, validates every DNS answer and connects to the validated address with the original TLS hostname. Callback consumers should deduplicate the stable `X-JM-Event-ID` across attempts.
