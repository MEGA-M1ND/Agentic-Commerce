# Cost-Capped Partial Stage-Aware Coding-Agent Benchmark

*Track 2 Phase 3 — concluded partial result: 31/180 scheduled runs.*

**Status:** Stopped by explicit user decision on cost grounds, 2026-08-17. Not a failure or infrastructure
stop — 0 unhandled crashes, 0 infrastructure failures, full test suite green (559 passed, 1 skipped)
throughout. All 31 completed runs are real, complete, evaluated records, preserved exactly as produced.

**Real spend: $18.79** (8.7M tokens; see "Pricing correction" below — an earlier estimate given mid-run was
wrong due to a stale rate constant, caught and fixed before this report was written).

**This report is NOT the pre-registered statistical result the experiment (`analysis/final_analysis_plan.json`)
was designed to deliver.** That plan requires 12 independent task units for its clustered bootstrap; this run
has complete data for 2 tasks and a single stray run on a 3rd. What follows is an honest descriptive account
of what the real data shows, explicitly flagged as directional, not conclusive.

---

## 1. What data actually exists

| Task | Language | Difficulty | Runs completed |
|---|---|---|---|
| `java-dubbo-11781` | Java | medium | 15/15 (all 5 arms × 3 reps) |
| `java-gson-1093` | Java | medium | 15/15 (all 5 arms × 3 reps) |
| `java-jackson-core-183` | Java | low | 1/15 (B_PLAN_CODE rep0 only) |
| (9 other tasks) | mixed | mixed | 0/15 each |

Both fully-sampled tasks are Java. **Zero Python tasks have any data.** This is a real, structural gap in
what can be concluded — nothing here speaks to the Python side of the design at all.

## 2. Pricing correction

While calculating a cost estimate for a possible continuation, we discovered `runners/_run_final_benchmark.py`
and `analysis/build_final_analysis.py` were using a stale per-token rate ($3/M input, $15/M output — an older
Sonnet-generation rate) instead of Claude Sonnet 5's actual current published rate ($2/M input, $10/M output,
verified against `platform.claude.com/docs/en/about-claude/pricing` on 2026-08-17). This was caught and fixed
*before* this report was finalized. All dollar figures in this document use the corrected rate. The bug never
affected token counts, model behavior, or evaluation outcomes — only the derived cost figure.

## 3. Headline findings (n=2 tasks — directional, not statistically conclusive)

### 3.1 Task difficulty can make architecture irrelevant
`java-dubbo-11781`: **15/15 runs across all 5 arms failed to produce a usable resolution.** 13/15 were
`TOOL_BUDGET_SATURATION` — every architecture, every repetition, exhausted its 12-turn repo-browsing budget
without ever attempting an edit. Planning, review, and requirement-recovery made **no observable difference**,
because none of them could even locate the right place to edit in time. This is a pure orientation bottleneck,
not a reasoning bottleneck — and it cost $17.07 combined for zero information about architecture differences.

### 3.2 Planning stages systematically triggered evaluator collisions
`java-gson-1093` tells almost the opposite story:
- `A_SINGLE` (no planner): **3/3 resolved**, cheapest arm ($0.15/run), and **never** touched the hidden
  test file.
- Every other arm (B/C/D/E — all include a planning stage): **12/12 runs edited the exact same test file**
  the hidden `test_patch` also touches (`gson/src/test/java/com/google/gson/stream/JsonWriterTest.java`).
  Every one of those 12 runs was compromised by it — either blocked outright (`TEST_PATCH_COLLISION`, 9
  cases) or apparently applying cleanly but then failing real tests (`FAIL_TO_PASS_FAILURE` +
  `PASS_TO_PASS_REGRESSION`, 2 cases; the collision-safe evaluator still recovers these to `resolved=True`,
  confirming it's the same interference pattern, just not a hard apply failure).
- Under the **collision-safe robustness evaluator** (which discounts exactly this class of interference), the
  underlying source fix in gson runs was correct in **8/9** of the primary-evaluator "failures" — meaning the
  agent had usually gotten the fix right; the primary metric was penalizing evaluator interference, not code
  quality.

This is exactly the kind of "architecture may modify test files more frequently than others, and that itself
affects benchmark compatibility" pattern `analysis/final_analysis_plan.json`'s collision-analysis section was
pre-registered to look for — and it produced a clean, complete, zero-`UNEXPLAINED_EVALUATOR_DIVERGENCE`
result on the one task where it had room to show up (`0` unexplained-divergence cases across all 31 runs).

### 3.3 Cost and latency scale steeply with stage count
| Arm | n | Primary resolved | Collision-safe resolved | Mean cost/run | Mean latency |
|---|---|---|---|---|---|
| A_SINGLE | 6 | 50.0% | 50.0% | $0.22 | 51.2s |
| B_PLAN_CODE | 7 | 0.0% | 57.1% | $0.43 | 85.0s |
| C_PLAN_CODE_REVIEW | 6 | 0.0% | 50.0% | $0.92 | 156.1s |
| D_REQUIREMENTS_PLAN_CODE | 6 | 16.7% | 50.0% | $0.55 | 109.1s |
| E_REQUIREMENTS_PLAN_CODE_REVIEW | 6 | 0.0% | 50.0% | $0.95 | 175.5s |

**Read this table with the sample sizes, not just the percentages** — each "rate" above is 3–7 runs, several
single-digit-numerator. A_SINGLE's apparent lead is real in this sample (and matches the mechanism found in
3.2 — it's the only arm that doesn't touch test files) but is not proof of a general effect. C and E cost
4–5x A_SINGLE per run for, in this sample, no primary-metric benefit — though the collision-safe numbers
suggest that's largely an evaluator-collision artifact on gson specifically, not necessarily a code-quality
gap. `regression_rate` for B (100%) is computed from a single qualifying run (the stray jackson-core run) and
should not be read as "B always regresses" — it's one data point.

### 3.4 Requirement recovery: present, but the signal is thin
Recall was 100% for every requirement-aware/planning arm's non-empty runs (B/C/D/E) vs 33% for A_SINGLE,
but `runs_with_requirement_recovery_data` per arm is only 3–4 — small enough that this reads as "plausible
direction," not a finding.

### 3.5 Contamination diagnostic
17 patch-present runs classified: 14 `LOW`, 3 `MEDIUM`, 0 `HIGH`. No exclusion-based robustness check was
needed since no `HIGH`-suspicion runs occurred.

## 4. What we could not determine

- Whether planning, review+revision, or requirement recovery **generally** improve resolved rate — the
  pre-registered bootstrap requires 12 task units; 2 complete tasks (both Java, both atypical in opposite
  directions — one where nothing worked, one dominated by a single collision mechanism) cannot support that
  claim in either direction.
- Anything about Python tasks specifically — zero Python data was collected.
- The four pre-registered primary contrasts (B−A, C−B, D−B, E−D): **not computable** with n=2 tasks under the
  frozen "TASK ID, with replacement" clustered-bootstrap design; `analysis/bootstrap_comparisons.json` and
  `permutation_comparisons.json` exist but their `usable_task_count` fields for these contrasts are correctly
  small (≤2), and neither should be read as a resolved verdict on any pre-registered question.

## 5. Recommended follow-up (single highest-value option)

Complete the remaining 10 tasks under the *exact same* frozen settings (schedule, methodology v6, model,
tool limit) to reach the pre-registered n=12 — this is the only way to actually answer the 4 primary
contrasts this design was built for. Rough cost, extrapolating from the corrected real per-arm rates above
across the remaining 10 tasks × 3 reps × 5 arms (150 runs): **~$80–110**, with real uncertainty since the two
tasks sampled so far are both atypically difficult Java tasks; Python tasks are very likely cheaper based on
prior smoke-phase evidence (Phase 2F/2G/2H's pylint task consistently cost less than the Mockito Java task
under comparable conditions).

A second, cheaper, genuinely different question — does this scaffolding help a *weaker* model (Haiku 4.5,
~$1/$5 per MTok) — remains available as a separate, non-comparable experiment; see the cost estimate
delivered in conversation for the A/B/D-only variant (~$21.50).

## 6. Artifacts

All 31 runs' full raw evidence, and every derived analysis file, are preserved under
`results/final_stage_aware_v2/`: `run_detail.jsonl`, `stage_detail.jsonl`, `arm_summary.json`,
`task_summary.json`, `language_summary.json`, `difficulty_summary.json`, `failure_analysis.json`,
`reviewer_analysis.json`, `requirement_analysis.json`, `repo_interaction_analysis.json`,
`collision_analysis.json`, `contamination_analysis.json`, `bootstrap_comparisons.json`,
`permutation_comparisons.json`, `efficiency_analysis.json`, `tool_budget_analysis.json`,
`experiment_manifest.json`, `analysis_plan.json` (verbatim copy of the frozen pre-registered plan).

**`FROZEN_ANALYSIS_PLAN.md`**, in this same directory, is the human-readable form of that same frozen plan —
preserved directly alongside this report (not just cross-referenced from `analysis/`) so a reader can compare,
side by side, what was pre-registered before the first Benchmark V2 LLM call against what this partial report
actually delivers. SHA256 of the frozen plan: `d0777e299497fbca043058aff146e34f27162e22d2a83e1b6bbfa4e69e4a110c` — matches
`experiment_manifest.json`'s `analysis_plan_sha256` field exactly (that manifest's `files` map covers the 17
files generated by the analysis build script; `CONCLUSION.md` and this file were added afterward and are not
in it).
