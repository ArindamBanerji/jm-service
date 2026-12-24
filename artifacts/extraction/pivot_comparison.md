# Phase 2b pivot comparison

Results use the same 150 held-out examples and seed-42 ProfileScorer geometry. For model-backed pivots, each domain reports the better 10-shot model where the table says best-per-domain.

| Approach | Metric | Insurance | Procurement | Trading | Overall |
|---|---|---:|---:|---:|---:|
| Continuous (Phase 2) | Per-factor/vector accuracy | 50.0% | 56.0% | 72.0% | 59.3% |
| EXP-EX-11 | Decision match | 64.0% | 70.0% | 80.0% | 71.3% |
| H2 (EXP-EX-8, best 10-shot) | Action match | 50.0% | 34.0% | 24.0% | 36.0% |
| H5 (EXP-EX-12, best 10-shot) | Categorical accuracy | 44.3% | 62.0% | 59.6% | 55.3% |
| H5 (EXP-EX-12, best 10-shot) | Decision match | 48.0% | 64.0% | 64.0% | 58.7% |

EXP-EX-11 top-2 match: 62.0% overall.

Best measured approach: **EXP-EX-11 scorer absorption** at **71.3%** overall decision match.
Recommendation: **SKIP TO FINE-TUNING (PHASE 5)**. KILL all prompt-based pivot approaches under the <75% decision-match gate.

The direct-action and discretized prompts do not clear the v10 gate. Fine-tuning remains a Colab follow-up, not a production implementation in this run. Dream enrichment and OCD remain gated and were not run.

Model selection details:
- H2 uses the better 10-shot action-match result per domain for the comparison row.
- H5 uses the better 10-shot categorical or decision-match result per domain for each row.
- The Sonnet 4.6 dated identifier was unavailable; the verified `claude-sonnet-4-6` model was used.
