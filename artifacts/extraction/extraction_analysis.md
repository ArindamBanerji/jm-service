# Extraction Layer Investigation

## Status

**KILL for the proposed automatic extraction hypotheses under the v9
phase-gated plan.** Phase 2 was run because v9 explicitly reopened factor
extraction after the Phase 1 routing finding, but its accuracy gate fired:
all Haiku 10-shot domain scores were below 70%, and the fallback Sonnet
10-shot scores were below 85% in every domain. Hypothesis testing, safety,
Entity Memory enrichment, and OCD phases were therefore not run.

## Pre-checks

| Item | Result |
|---|---|
| GAE import | `gae.profile_scorer.ProfileScorer`; conservation helpers from `gae.calibration` |
| GAE version | `0.9.0` |
| Haiku smoke test | `claude-haiku-4-5-20251001` passed |
| Original Sonnet ID | `claude-sonnet-4-5-20241022` returned 404 |
| Working Sonnet ID | `claude-sonnet-4-6` passed with the current API |
| Opus smoke test | `claude-opus-4-6` passed |
| API credential | Present, never written to artifacts |

The retired Sonnet identifier was replaced after checking the current
Anthropic model list. The working model IDs are recorded in the Phase 0
artifact.

## Phase 0 — EXP-EX-5

Twenty representative inputs were sent independently to Haiku, Sonnet, and
Opus with only the domain schema and source text. The artifact contains 60
model responses and per-input, per-factor standard deviations.

The mean agreement is non-finite because one model response omitted a factor
object. Several edge cases also exceeded the 0.15 flag threshold. The design
rule therefore marks the task as inherently ambiguous and sets the Phase 2
tolerance to the maximum agreement-based fallback of `0.20`. This is a warning
about the gold-label task, not evidence that extraction is accurate.

## Phase 0.5 — EXP-EX-4

Decision: **CONTINUE the safety experiments and DEFER production extraction.**

No customer request for text-in extraction is recorded. Text-in could expand
the buyer pool for Zapier, Make, and n8n operations teams, and a design-partner
pilot could reach a first customer in three to six months after a concrete
request. The feature remains secondary to the accumulated-learning product.

## Phase 1 — scorer corruption

| Experiment | Condition | Accuracy delta at 10% | Result |
|---|---|---:|---|
| EXP-EX-2 | Uniform factor noise | -0.20pp | Within the `<3pp` gate |
| EXP-EX-2 | Realistic two-factor noise | 0.00pp | Within the `<3pp` gate |
| EXP-EX-2 | Mixed 70/30 mode | -0.20pp | Within the `<3pp` gate |
| EXP-CR-2 | Random category misrouting | **-6.40pp** | **Exceeds the 3pp kill threshold** |

EXP-EX-2 alone would support conditional continuation. EXP-CR-2 demonstrates
that category misrouting contaminates the end-to-end learning path beyond the
design's safety limit. At 15% misrouting the loss reaches -12.20pp and the
category drift threshold is crossed.

## Phase 2 — EXP-EX-1 extraction accuracy

The corpus contains 180 examples, with 60 examples per domain, 10 few-shot
examples per domain, and 50 held-out test examples per domain. The design
document lists 15 easy, 15 medium, 10 hard, and 10 edge examples, which sums
to 50 rather than 60. The additional 10 examples per domain were assigned to
the medium bucket and this discrepancy is recorded in `data_review.md`.

The Phase 0 tolerance was 0.20. Haiku was evaluated at 0, 3, 5, and 10
shots. Because the 10-shot results were below 85% in every domain, the
required Sonnet fallback used the available model `claude-sonnet-4-6` after
the requested dated model returned HTTP 404.

| Model | Insurance | Procurement | Trading |
|---|---:|---:|---:|
| Haiku, 10-shot overall factor-vector accuracy | 36% | 56% | 42% |
| Sonnet, 10-shot overall factor-vector accuracy | 50% | 44% | 72% |

The v9 gate is: if all Haiku 10-shot domain scores are below 70% and all
Sonnet 10-shot domain scores are below 85%, stop. Both conditions are true.
The outcome is **KILL for H1 factor extraction, H2 direct action, H3
confidence blend, and H4 retrieval-augmented extraction in this experiment
program**. No claim is made about a future design with a new corpus,
human-confirmed labels, or a different model family.

## Phase-gated stop

EXP-EX-7, EXP-EX-8, EXP-EX-9, EXP-EX-10, EXP-SEC-1, EXP-SEC-2, EXP-DW-1,
EXP-DW-2, and EXP-OCD-1 were not run. This is intentional. Running the
hypothesis and safety phases after the v9 accuracy kill would violate the
authority document's phase gate and would not produce valid evidence for a
winner. Qwen, Colab, and true OCD follow-ups remain out of scope until a new
accuracy experiment clears the gate.

The GAE conservation status was recorded on every update. These runs are
CPU-only, seeded with NumPy seed 42, and use the installed `ProfileScorer`
API. Factor perturbations are clipped to [0, 1] exactly as specified. The
results are a controlled scorer-corruption experiment, not a claim about
production extraction accuracy.

## Decision matrix application

The relevant row is the misrouting safety failure. The observed 10% loss is
greater than 3pp, so automatic category routing is **KILL**. Because the
feature depends on routing raw text into the correct scorer category, the
combined automatic extraction path is also **KILL** until a separately
validated routing confirmation or shadow-only design passes a new safety
experiment.

## Not run because of the phase gate

EXP-CR-1, EXP-SEC-1, EXP-SEC-2, EXP-DW-1, EXP-DW-2, and EXP-OCD-1 were not
run. No BUILD decision is made for Dream Enrichment or OCD. The automatic
category-routing kill from Phase 1 remains in force, and the Phase 2
accuracy kill independently blocks the four proposed extraction hypotheses.

Artifacts:

- `experiments/extraction/exp_ex5_ambiguity.py`
- `experiments/extraction/exp_ex2_noise.py`
- `experiments/extraction/exp_cr2_misroute.py`
- `experiments/extraction/scorer_utils.py`
- `artifacts/extraction/ex5_inputs.json`
- `artifacts/extraction/ex5_ambiguity_results.json`
- `artifacts/extraction/exp_ex4_product_value.md`
- `artifacts/extraction/ex2_noise_results.json`
- `artifacts/extraction/cr2_misroute_results.json`

## Phase 2b — pivot results

EXP-EX-11 decision match was 64% for insurance, 70% for procurement, and 80% for trading, or 71.3% overall. The scorer does not absorb the continuous extraction errors strongly enough to make the path safe.

H2 direct action best-per-domain 10-shot match was 50.0%, 34.0%, and 24.0%, or 36.0% overall. It is not viable under the 70% floor.

H5 discretized extraction best-per-domain categorical accuracy was 44.3%, 62.0%, and 59.6%; decision match was 48.0%, 64.0%, and 64.0%, or 58.7% overall.

**Phase 2b decision: SKIP TO FINE-TUNING (PHASE 5).** KILL all prompt-based pivot approaches under the <75% decision-match gate.

Fine-tuning H6 is not tested and is the only remaining path in the v10 plan. Dream enrichment and OCD remain gated behind a qualifying pivot and were not run.
