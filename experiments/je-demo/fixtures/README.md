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
