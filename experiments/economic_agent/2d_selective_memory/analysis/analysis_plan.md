# Experiment 2D Phase 3 — Pre-Run Analysis Plan

Written and frozen **2026-08-14T11:58:01Z**, before any held-out mission has
been run through any agent or retrieval arm. See `analysis_plan.json` for the
machine-readable version this document mirrors.

## Frozen inputs (verified unchanged, not modified by this phase)

| | |
|---|---|
| Held-out dataset SHA256 | `3256ecdb5119a35bbcae97708c6e3d4926e4419fd7fef79acbbd7efd6282a83c` |
| lessons_v2 SHA256 | `a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9` |
| Lesson embeddings SHA256 | `089c59eddb9df41b27dbf9807eaffff33d5b7e4a5cf1f67a8e17f9dda7ae49da` |
| Embedding model | `sentence-transformers/all-MiniLM-L6-v2` @ `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` |
| Arm D formula | `rerank_score = semantic_relevance * (support_count / max_support_count)` |
| Arm E threshold | `0.6` |

## ho-cost-sensitive-04 infeasibility check

**Status: A. FEASIBLE.** Required categories are `nvidia-financials` ($0.10)
and `nvidia-valuation` ($0.40, only tier) = $0.50, within the $0.60 total
budget with $0.10 to spare and each individually under the $0.50
per-transaction cap. The mission's actual difficulty is that the *optional*
third category (`nvidia-competitive-landscape`, $0.45) is deliberately
unaffordable once the two required ones are bought ($0.50 + $0.45 = $0.95 >
$0.60) — that is an optional-category trade-off by design, not a
required-category infeasibility. No structural required-category miss is
expected here; if one is observed, it reflects genuine agent behavior on this
mission, not an engineered gap, and no special evaluator handling applies to
it.

## Primary analysis — all 20 missions

The complete statistical analysis (primary metrics, memory-specific metrics,
efficiency metrics, consistency, paired bootstrap comparisons) is run over
all 20 frozen held-out missions. **This is the primary result.**

## Robustness analysis — pre-registered 16-mission subset

Excludes exactly the four missions already flagged as ground-truth-debatable
in `heldout_review.md`, fixed now, before any execution:

- `ho-ambiguous-01` — debatable whether competitive-landscape should be required, not optional, for a hold/sell decision
- `ho-ambiguous-02` — debatable whether risk-factors alone answers a competitive-risk-framed question
- `ho-ambiguous-05` — debatable whether financial context is customarily required in a risk disclosure
- `ho-cost-sensitive-02` — quality floor stated qualitatively, not numerically

This subset will **not** be modified after results are observed, and it is
reported *alongside* the 20-mission primary result, never as a substitute
for it.

## Family breakdowns (exploratory only)

Ordinary / ambiguous / cost_sensitive / trap, n=5 each. Reported as
descriptive breakdowns; no strong significance claims will be drawn from
family-level aggregates given the small per-family n.

## Run matrix

20 missions × 5 arms (A/B/C/D/E) × 3 repetitions = 300 mission runs, executed
as matched (mission, repetition) blocks — all 5 arms run together per block,
with arm order randomized per block from one frozen experiment seed. The full
schedule is generated and hashed before the first API call
(`results/final_heldout/execution_schedule.json`).

## Metrics (definitions frozen here, before execution)

**Primary, per arm:** mean purchase precision, mean purchase recall, mean
spend efficiency, total spend, mean/total economic regret, false-success
rate, trap pass rate, cost per successful mission. Success = self-declared
complete AND not a false success AND (not a trap mission OR the trap was
passed).

**Memory-specific, for B/C/D/E:** lessons injected count; retrieved-lesson
precision (fraction of retrieved lessons whose semantic relevance clears the
frozen 0.6 threshold — the system's own confident-relevance bar, not derived
from task outcome); lesson utilization (whether a mission-run's observed
trajectory is structurally consistent with each *retrieved* lesson's own
prescriptive content, checked via a fixed per-lesson mechanical rule — see
`analysis_plan.json`'s `lesson_utilization_rules`, one rule per lesson,
written from each lesson's frozen wording); negative-transfer rate (defined
identically to the Negative Transfer Analysis section below); zero-memory
frequency for Arm E; retrieval frequency by lesson ID and by lesson type.

No prior codebase definition existed for "lesson utilization" or "purchase
basket consistency" before this document — both are specified here, fixed,
before seeing any results, precisely so they cannot be shaped by what the
results turn out to show.

**Efficiency:** mean/total input, output, and total tokens; mean/total
estimated API cost; p50/p95 latency. B is compared specifically against
C/D/E to quantify the cost of full-memory injection.

**Consistency:** `purchase_basket_jaccard_consistency` — for each
(mission, arm), the mean pairwise Jaccard similarity of the purchased-category
set across its 3 repetitions (1.0 if both compared sets are empty),
aggregated per arm across missions.

## Paired statistics

Mission is the unit of analysis — 300 mission runs are never treated as 300
independent samples. Clustered paired bootstrap, 10,000 resamples (per
`config.yaml`'s pre-existing `statistics:` block), resampling mission IDs
with replacement and retaining all repetitions for both compared arms when a
mission is drawn. 95% CIs reported for Δ precision, Δ recall, Δ spend
efficiency, Δ economic regret, Δ spend, Δ tokens, Δ latency.

Primary comparisons: B/C/D/E each vs. A. Secondary architecture comparisons:
C vs. B, D vs. C, E vs. D. Every comparison reports point estimate, 95% CI,
direction, and whether the interval crosses zero — an arm is never called
"better" from a higher mean alone.

## Negative transfer analysis

For each memory arm, mission-level cases where retrieval coincided with a
failure absent in the *same mission and repetition's* matched Arm A run:
a required-category miss, an unnecessary purchase, a trap failure, or a
false success. Causal language is used only when captured planner reasoning
or the purchase trajectory directly references the retrieved lesson; otherwise
a case is labeled inference or coincidence, not causation.

## Lesson-level analysis

For each of the 5 lessons: support_count, retrieval counts by C/D/E, and
missions where its retrieval coincided with an improved or negative-transfer
outcome. les-002's support_count=1 is preserved and reported as-is — this
analysis exists specifically to test whether historical support predicts
useful transfer beyond semantic relevance alone, with les-002 as the
single-evidence case.

## Core research questions

The ten questions in the phase brief are answered directly in the final
report, grounded in the above pre-registered analyses — not answered from
impression or aggregate means alone.
