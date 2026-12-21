# Enterprise Brain scenario fixtures

Run the scripts from `experiments/je-demo`. Use a dedicated tenant. Each seed replaces spaces whose names match its JSON file, including their previous decisions. Other space names are left alone. The six fixtures together create ten spaces. To keep all ten on a hosted service, use a scale tenant. With `--cleanup`, a three-space allowance is sufficient. Public registration via `--email` creates a free one-space tenant. For a multi-space or resumable run, supply an existing owner key via `JM_API_KEY` or `--api-key`.

```sh
python fixtures/seed_eb03.py --base "$JM_BASE"
python scenario_runner.py --base "$JM_BASE" --output test_report.json
python scenario_runner.py --base "$JM_BASE" --scenarios eb01,eb03 --screenshots --cleanup --output report.json
```

The client accepts a service origin, the combined service's `/jm` mount, or an explicit API base ending in `/v1`. The optional browser capture requires Chromium and a served product shell at `/jm/brain/`. It loads the repository's `brain.html` with the selected API base, selects the relevant feature tab, and checks the live space or cohort data before saving the image. EB-02 shows the old policy’s gate in the Brain tab. The routed receipts for both dates appear in the report.

## Dispatch timing

JM assigns the issue time. Its accuracy-drop alert needs 100 baseline and 100 recent receipts per agent, in different server-day windows. On an ordinary server, seed the first phase, retain its space, and run the second phase after the reported `baseline_ready_at`, within the server’s baseline lookback. A premature continuation performs no recent writes. Use the same tenant for both commands.

```sh
python fixtures/seed_eb06.py --base "$JM_BASE" --dispatch-phase baseline
python scenario_runner.py --base "$JM_BASE" --scenarios eb06 --dispatch-phase recent --output dispatch.json
```

The local integration host runs the actual JM HTTP routes with in-memory storage, a multi-space test allowance, and a controlled issuance clock for the first 500 dispatch receipts. It exercises the same client, scoring, verification and alert code in a single run. The test host binds only to loopback. Real deployments receive no clock override. A missing or premature alert is recorded as a failure.

To reproduce the local report, run `python tests/demo_host.py --output test_report.json`. Add `--screenshots` after building `jm-frontend`. Run `python -m pytest experiments/je-demo/tests/ -v` from the JM repository root for the fixture, runner and existing demo tests.

## Reading the results

- **EB-01** has nine centroid vectors across six factors. Forty of fifty synthetic review outcomes confirm the recommendation. A successful transfer reproduces the trained donor ranking on the same factors, with zero recipient verifications.
- **EB-02** issues eighty packets under the old policy, with fifty finals and thirty pending. Its exclusive end date leaves December 31 uncovered. The runner checks December 30 and January 1. The explicitly addressed non-policy spaces use distinct fixture dates for compatibility with older service versions.
- **EB-03** uses the same case reference across buyer, AP and treasury. The fixture creates a supplier and item, links them with the supported `related_to` edge and `supplies` metadata, and tags the case receipts. The runner checks receipt IDs, chain history, target space IDs, and propagated factor values.
- **EB-04** preserves JM’s wire value `PROPOSE` for the advisory tier. Six verified serial conflicts remain in shadow next to the qualified routine queue.
- **EB-05** exercises a threshold boundary. Thirty verified overrides leave the shift queue below its threshold and one confirmation short of the signal needed to qualify. The ten verified disputes are still below the separate twenty-verification minimum. These synthetic labels make the two reasons for closure visible.
- **EB-06** uses stable UUIDs for the API’s agent field. Their human-readable aliases are in the fixture and the report. The five real cohort rows and the alert supply the measured aggregate and per-agent accuracies.

The fixtures specify synthetic confirmation or override outcomes relative to the issued recommendation. The report retains the actual API scores, gates and conservation measurements. These runs measure workflow behavior on fixtures and do not estimate operational accuracy.

## Interactive Scale Intelligence and Expertise Transfer demos

The HF Brain page and the v8 scenario catalog use the same two tabs. Connect with a key for a dedicated demo tenant. The browser keeps credentials in memory and uses the live Railway JM API. Run the preparation commands from `experiments/je-demo` with `JM_API_KEY` set in the environment.

Prepare Linda and Priya once. The seed reuses the EB-01 schemas, factors and first 50 outcomes, then adds 150 reviews to measure 184 confirmations in 200. The 35-decision shadow estimate comes from Linda’s first actual gate opening. The 50-count indicator is the API’s transfer-readiness recommendation. Priya’s category gate is shown separately.

```sh
python seed_du34.py insurance --base "$JM_BASE"
```

Prepare one untouched dispatch seed and one working slot per simulation round. Each uses EB-06’s five agents and 1,000 decisions. Allow four spaces for insurance, dispatch and one working slot. Use a separate tenant for each concurrent presenter. Only the named DU-34 spaces are replaced when preparing their initial phase. The two dispatch phases must use the same tenant.

```sh
python seed_du34.py dispatch --slot seed --dispatch-phase baseline --base "$JM_BASE"
python seed_du34.py dispatch --slot 01 --dispatch-phase baseline --base "$JM_BASE"
# After both reported baseline_ready_at timestamps, within the cohort lookback:
python seed_du34.py dispatch --slot seed --dispatch-phase recent --base "$JM_BASE"
python seed_du34.py dispatch --slot 01 --dispatch-phase recent --base "$JM_BASE"
```

The bars measure the tagged recent seed plus simulation receipts. The line includes baseline receipts as well. Alerts and the ten-window drill-down use the server’s own issuance clock. A recovery click adds 20 confirmations. Repeat batches until the rolling alert clears. Reset always rereads the untouched seed. A new simulation after reset uses the next unused working slot, so prior outcomes remain auditable. Prepare additional slots such as `02` for further rounds. An alert can age out on a long-lived deployment, even if its fixture chart remains unchanged.

Run the browser suite with `python -m pytest experiments/je-demo/tests/test_du34.py -v` from the repository root. The integration host uses the real routers with two-day-old dispatch baseline receipts. The four screenshot artifacts are in `experiments/je-demo/scenario_screenshots/du34/`. Publish the HF mirror’s `brain.html`, `field-demos.js` and `field-demos.css` together.
