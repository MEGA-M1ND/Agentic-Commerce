# Track 2 Phase 3 -- Final Analysis Plan (Pre-Registered)

**Frozen.** SHA256 of the canonical JSON form (before this hash field was appended): `d0777e299497fbca043058aff146e34f27162e22d2a83e1b6bbfa4e69e4a110c`

This plan is frozen BEFORE the first Benchmark V2 LLM call. It may not be modified based on observed
results. An implementation bug discovered later is documented and fixed in code without changing the
statistical question asked.

## Frozen experiment
- Benchmark V2: 12 tasks (6 Python / 6 Java; 4 low / 4 medium / 4 high; 9 bug_fix / 3 feature)
- 5 arms x 3 repetitions = 180 runs, 540 expected model-stage calls
- Execution schedule: `results/execution_schedule_v2.json` (unchanged, not regenerated)
- Methodology: `methodology_manifest_v6.json` (SHA256 `ce31bdae0cc598213b14a4afff852ab9b25ca3a8f24dc85662fdb0e49571816e`)
- Repo-tool turn limit: 12 (frozen, not raised even on saturation)
- Requirement-recovery threshold: 0.45

## Primary outcome
**RESOLVED_RATE** via the benchmark-compatible primary evaluator: base -> agent system-generated patch ->
verify -> hidden test_patch -> FAIL_TO_PASS/PASS_TO_PASS tests. A `TEST_PATCH_COLLISION` never relabels a
successfully-applied agent patch as `AGENT_PATCH_INVALID`.

## Robustness evaluator
**COLLISION_SAFE_RESOLVED_RATE**, reported side by side with the primary rate -- never a replacement, never
silently promoted. If arm ranking differs between the two, the report states the conclusion is
evaluator-sensitive.

## Primary causal contrasts (pre-registered)
1. B - A: does planning help?
2. C - B: does review+revision help after planning?
3. D - B: does requirement recovery help beyond planning?
4. E - D: does review+revision help after requirement recovery?

## Secondary contrasts
C-A, D-A, E-A, E-C, and the exploratory interaction (E-D) - (C-B), interpreted cautiously.

## Experimental unit
The **task** (12 independent units). 3 repetitions are nested stochastic observations, never treated as
180 independent samples. Task x arm means are computed first; arms are compared via the 12 paired
task-level values.

## Primary statistics
Clustered paired bootstrap: 10,000 resamples of TASK IDs (with replacement, retaining all 3 repetitions
for both compared arms), 95% CI. Point estimate + CI + zero-crossing reported for every contrast. Raw
aggregate means alone never justify a superiority claim.

## Small-N sensitivity
A deterministic paired sign-flip/permutation test on the 12 task-level deltas -- secondary evidence only,
never substituted for the bootstrap result based on which looks more favorable.

## Failure taxonomy (fixed in advance)
NO_EDIT, TOOL_BUDGET_SATURATION, STRUCTURED_OUTPUT_ANOMALY, INVALID_AGENT_OUTPUT, AGENT_PATCH_INVALID,
TEST_PATCH_COLLISION, FAIL_TO_PASS_FAILURE, PASS_TO_PASS_REGRESSION, ENVIRONMENT_FAILURE,
NETWORK_FAILURE_EXHAUSTED, OTHER_AGENT_FAILURE, plus UNEXPLAINED_EVALUATOR_DIVERGENCE (pre-registered per
Phase 2H's one unresolved development case). No post-hoc category invention.

## Result artifacts
New immutable directory `results/final_stage_aware_v2/` -- 17 files including run_detail.jsonl,
stage_detail.jsonl, arm/task/language/difficulty summaries, failure/reviewer/requirement/repo-interaction/
collision/contamination analyses, bootstrap/permutation comparisons, and an efficiency analysis. Smoke
results are never overwritten.

## 17 core questions
1. Does planning improve repository-task success over a single grounded coder?
2. Does a review + revision loop improve performance beyond planning?
3. Does explicit requirement recovery improve performance beyond planning?
4. Does review remain useful after explicit requirement recovery?
5. Which architecture has the highest benchmark-compatible resolved rate?
6. Which architecture has the highest collision-safe resolved rate?
7. Are those winners statistically distinguishable?
8. Which architecture provides the best success-per-dollar and success-per-token efficiency?
9. Do multi-stage architectures reduce regressions?
10. Do they improve implicit-requirement recall?
11. Does improved requirement recall actually translate to more resolved tasks?
12. Do additional stages increase or reduce repository browsing?
13. Does Java show greater tool-budget saturation than Python?
14. Do reviewer revisions repair more mistakes than they introduce?
15. Are results sensitive to hidden-test collisions?
16. Are conclusions sensitive to HIGH contamination-suspicion cases?
17. Does any additional stage clearly earn its complexity?

## No mid-benchmark changes
Once the first final-benchmark LLM call occurs, prompts/schemas/model/temperature/tool limit/repo tools/
edit tools/retry policy/task dataset/hidden requirements/requirement threshold/evaluator ordering/
collision-safe evaluator/contamination diagnostic/repetitions/execution schedule/statistical analysis
plan are all frozen. A discovered bug is documented, not silently patched.
