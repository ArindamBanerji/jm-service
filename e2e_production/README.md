# E2E production tests

These smoke tests call the live combined DLJ and JM Railway deployment. They create JM scores and verifications. The billing suite temporarily overrides a tenant tier, then restores its original tier in a `finally` block. Use a dedicated test tenant and space.

## Setup (PowerShell)

```powershell
$env:PROD_BASE_URL = "https://dlj.dakshineshwari.net"
$env:JM_API_KEY = "<test-tenant-key>"
$env:OPERATOR_TOKEN = "<operator-token>"
$env:JM_E2E_TENANT_ID = "<expected-test-tenant-uuid>" # optional guard
$env:JM_E2E_SPACE_ID = "<reported-evidence-space-uuid>" # optional selection
$env:DLJ_ADMIN_KEY = "<dlj-admin-key>" # optional
```

Install `httpx` and `graph-attention-engine[hosted]`. On Windows, install `truststore` to use the operating system's trusted certificate authorities. Use a JM owner key: each JM suite creates and deletes a temporary space when the test tenant has none. If the tenant has spaces, the API suite needs one with reported evidence. The operator endpoint must already be deployed for the billing suite.

## Run

```powershell
python e2e_production/run_all.py
python e2e_production/test_jm_api.py
python e2e_production/test_jm_billing.py
python e2e_production/test_dlj_smoke.py
```

The harness in `harness.py` provides HTTP helpers, assertions, and a summary. JM paths are relative to `/jm` (`/health`, `/v1/usage`); DLJ paths are relative to `/`. Add a suite by importing `E2EHarness`, recording checks, and returning `h.exit_code()`.

These scripts suppress response bodies and credentials in failure output. They do not deploy code; run them against Railway after deploying the operator route and usage response change.
