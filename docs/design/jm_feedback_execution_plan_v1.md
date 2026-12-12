# JM v3.2 expert feedback execution plan

The [feedback design](jm_expert_feedback_design_v3.md) extends the [master plan](jm_v2_execution_plan_v1.md) after its 17 prompts and 13 slots. Dispatch the five JM changes serially on the integrated checkout. The one independent GAE package can ship during v3.1 or Slot 14. Budget 18 engineer-days, 16 elapsed days if GAE overlaps Slot 14. External pilot evidence collection is additional.

| Slot | Prompt | Dependency | Working days | Design §12 proof ownership |
|---|---|---|---:|---|
| Independent B prerequisite | GAE-FB-01 pair kernel | 0.10.0 source/wheel parity | 2 | 1 numerical |
| 14 / A | JM-FB-01 outcomes and effective labels | Qualified Slot 13 | 4 | 2, 3, 4 |
| 15 / B | JM-FB-02 preferences and receipt precedence | Slot 14 + released GAE wheel | 3 | 1 hosted, 9 |
| 16 / C | JM-FB-03 dynamics and controller integration | Slot 15 | 3 | 5, 6 |
| 17 / D | JM-FB-04 sampling and clients | Slot 16 | 3 | 7 |
| 18 / E | JM-FB-05 qualification | Slot 17 | 3 | 8, 10; repeat all ten |

### Common dispatch block — include with every prompt

Read session state first, codex_prompt_guidelines.md, master §§4–8, 15–18, 21, the feedback design and the master plan's common dispatch and verification instructions. Record both source revisions, installed versions and import paths. Confirm actual schema head, feature flags, DB/engine and outstanding founder decisions. Follow the master frontend build, unfiltered pre/post baselines, retry/stop rules and unchanged raw API assertions. Use isolated product/journal DBs. Only the GAE numerical ticket overlaps JM; freeze its API first and integrate via a versioned wheel. Defer SDK/callback edits until that wheel ships. No overlapping migrations or branches to reconcile. Standalone GAE work can overlap existing JM slots provided no GAE release/pin changes race it.

From JM root run the common suite before and after each JM ticket. Run its targeted checks below. For **each** ticket run mypy from its owning repository after each edited Python file and at completion. End every prompt with a line-by-line review of every changed function covering failures, rollback, tenant isolation, replay and erase/restore. Append its §7 session entry last with baseline/final counts, files, mypy, revisions and proof evidence. GAE uses its own session log; JM records the pinned artifact at Slot 15.

```powershell
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2
Push-Location hosted
python -m pytest tests/ -q --timeout=120 --reruns 1 --reruns-delay 2
Pop-Location
python -m pytest tests/cdk/ -q --timeout=120
python -m mypy "$changedFile" --config-file pyproject.toml
python -m mypy @changedPython --config-file pyproject.toml
```

### GAE-FB-01 · Geometry-only pair operation

**Astra / high · 2 days · group 1.** From the sibling GAE repo inspect installed GLVQScorer.update, nearest-prototype selection, ProfileScorer checkpoint and packaging. Own gae/glvq_scorer.py and tests/test_preference_kernel.py. Extend with a shared array kernel and a GLVQ pair method. Accept finite normalized factors, distinct named actions, stable ties, explicit tau, margin and eta. Prove the analytical gradient, soft-target saturation, opposite directions, unit-box projection, frozen state, unchanged counters and one- versus many-prototype parity. Qualify public imports and wheel in a clean env. Record release/hash for Slot 15.

```powershell
python -m pytest tests/test_preference_kernel.py tests/test_glvq_scorer.py tests/test_profile_scorer.py -q --timeout=120
python -m pytest tests/ -q --timeout=120
python -m build
```

### JM-FB-01 · Metric contracts, outcome intake and gate projection

**Spark / high · 4 days · groups 2–4.** Read gate.py, oracle, flows, model metadata, the final connector event and erasure contracts. Own the single additive hosted migration for all §7.1 relations, hosted/jm_hosted/feedback/{metrics,outcomes,effective_labels}.py, scoped router wiring, purge integration and hosted/tests/feedback/test_outcomes.py. Install the exact integrated parent head. Transactionally validate/freeze contracts, admit connector events, compute historical midrank and signed quality and persist bounded shadow effects. Integrate the one-source-per-receipt projection behind a default-off flag. Keep billed verification and autonomous ceilings independent. Prove ties, direction, 19/20 and 49/50 boundaries, replay conflict, simultaneous freeze/submit, mixed trust, different executed action, late label, tenant isolation, ZDR and restore purge. Accept only one schema head on both supported backends.

```powershell
cd hosted
python -m alembic heads
python -m pytest tests/feedback/test_outcomes.py tests/test_gate.py tests/test_entity_erasure.py -q --timeout=120
```

### JM-FB-02 · Same-receipt preferences

**Astra / high · 3 days · groups 1 and 9.** Read released kernel tests, issuance sidecar, replay digest and signed checkpoint logic. Own hosted dependency pin, feedback/preferences.py, receipt-effect commit tail, route and hosted/tests/feedback/test_preferences.py. Use immutable top two, issuance factors, actor assignment and active-epoch geometry. Implement scoped replay before mutable reads, effect CAS, projected MAC checkpoint and conflict/rebuild rules. Accept byte-compatible raw scores, identical winning pair movement for singleton geometry, no verification counter increments and one committed effect through races, lost responses, verify precedence and restore.

```powershell
cd hosted
python -m pytest tests/feedback/test_preferences.py tests/test_entity_scoring.py tests/test_compat.py -q --timeout=120
```

### JM-FB-03 · Regime detector, enrichment and AgentEvolver

**Astra / high · 3 days · groups 5–6.** Read Dream leases, frozen baseline, AE proposal/shadow/promotion interfaces and feedback §§4, 6, 12.1. Own feedback/{dynamics,regime_worker}.py, Dream handler registration and hosted/tests/feedback/test_dynamics.py. Persist deterministic bounded buffers, two-sided CUSUM, NPR and cosine, with dwell and epoch resets. Apply the read budget and enqueue one shadow proposal per sustained drift episode. Accept replay-equivalent state after lease loss, isolation across partitions, all five regimes, flat and zero-step series, measured run length/delay, bounded reads, suppression on recovery and promotion/rollback only through existing AE policy.

```powershell
cd hosted
python -m pytest tests/feedback/test_dynamics.py tests/feedback/test_preferences.py -q --timeout=120
```

### JM-FB-04 · Audit assignments, SDKs and callback

**Spark / high · 3 days · group 7.** Read both actual SDK packages, existing optional-import and callback evidence tests, master §8 and §12.1 feedback wire rules. Own feedback/sampling.py, summary/suggestion routes, sdk/src/jm_sdk/{client,models}.py and public GAE graph_attention_engine/hosted/{client,models}.py and integrations/langchain/callback.py under graph_attention_engine. Add corresponding tests below. Persist one random invitation decision per issuance, bounded assignment capacity, authenticated claims and nonresponse. Deliver both mount paths, typed SDK operations and callback outcome submission on the original receipt. Accept stable replay after ambiguous transport, signed and reported policies, foreign-scope denial, immutable raw method signatures and independent optional import.

```powershell
python -m pytest sdk/tests/ -q --timeout=120
cd hosted
python -m pytest tests/feedback/test_sampling.py -q --timeout=120
cd ../../graph-attention-engine-v50
python -m pytest tests/test_hosted/ tests/test_public_langchain_integration.py -q --timeout=120
```

### JM-FB-05 · Pilot qualification

**Astra / high · 3 days · groups 8 and 10, integrated rerun of 1–10.** Read the preceding evidence reports, founder decisions, eligibility policy, audit denominators and disaster-recovery protocol. Own hosted/tests/feedback/test_qualification.py and a synthetic benchmark/report under experiments/feedback/. Replay 1,000+ chronological decisions with frozen seeds and a verify-only control. Report reviewed receipts, minutes, invitations/nonresponse, action accuracy, effective support, false alarms, enrichment reads and automation by category including sparse cohorts. Demonstrate mature-outcome agreement against independent audit labels. Exercise all three deployment vetoes, CAS races, out-of-order arrival, model swap, key rotation, pre-erasure restore and cross-tenant isolation on real service paths. Record actual plans, latency and resource use against master limits. A missing guard, unapproved metric or insufficient pilot evidence leaves the affected rollout in shadow. Accept engineering proofs separately from pilot approval.

```powershell
cd hosted
python -m pytest tests/feedback/ tests/test_entity_erasure.py tests/test_evidence_policy.py tests/test_gate.py -q --timeout=120
```
