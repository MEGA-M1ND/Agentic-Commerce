"""One-shot script: build and freeze analysis/final_analysis_plan.json +
final_analysis_plan.md, BEFORE any Benchmark V2 LLM call (Phase 3, Task 0).
Not part of the permanent package -- run once, delete; the frozen outputs
are the artifacts that matter."""
import hashlib
import json
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent
ANALYSIS_DIR = TRACK_ROOT / "analysis"

plan = {
    "schema_version": "track2-final-analysis-plan-v1",
    "phase": "3",
    "title": "Final Stage-Aware Coding-Agent Benchmark -- Pre-Registered Analysis Plan",
    "frozen": True,
    "created_at": "2026-08-17T09:00:00Z",
    "created_before_first_benchmark_v2_llm_call": True,
    "immutability_rule": (
        "After the first final-benchmark LLM call, this plan may NOT be modified based on observed results. "
        "If an implementation bug in analysis CODE is later discovered, the original plan is preserved, the "
        "bug is documented, and code is fixed WITHOUT changing the statistical question being asked."
    ),

    "frozen_experiment": {
        "benchmark": "Benchmark V2, 12 frozen repository tasks",
        "task_dataset_sha256": "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c",
        "language_distribution": {"python": 6, "java": 6},
        "difficulty_distribution": {"low": 4, "medium": 4, "high": 4},
        "task_type_distribution": {"bug_fix": 9, "feature": 3},
        "repetitions": 3,
        "arms": ["A_SINGLE", "B_PLAN_CODE", "C_PLAN_CODE_REVIEW", "D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"],
        "total_final_runs": 180,
        "expected_stage_calls_per_arm": {"A_SINGLE": 1, "B_PLAN_CODE": 2, "C_PLAN_CODE_REVIEW": 4, "D_REQUIREMENTS_PLAN_CODE": 3, "E_REQUIREMENTS_PLAN_CODE_REVIEW": 5},
        "expected_total_model_stage_calls": 540,
        "execution_schedule": "results/execution_schedule_v2.json (schedule_sha256=a963a0c8a6a2ebcdf63ddc4a6784789e3c452aa2a7de8e3b4368f884d78e8a87) -- 36 blocks (12 tasks x 3 repetitions), each block's arm_order is the frozen randomized run order; NOT regenerated."
    },

    "frozen_methodology": {
        "manifest": "methodology_manifest_v6.json",
        "manifest_sha256": "ce31bdae0cc598213b14a4afff852ab9b25ca3a8f24dc85662fdb0e49571816e",
        "repo_tool_turn_limit": 12,
        "repo_tool_turn_limit_frozen": True,
        "requirement_recovery_threshold": 0.45,
        "patch_transport": "system-generated git diff from the writable coder workspace -- model-authored unified diff text is never authoritative",
        "reviewer_arm_sequences": {
            "C_PLAN_CODE_REVIEW": "planner -> coder_v1 -> reviewer -> coder_revision -> evaluate final_revision_diff",
            "E_REQUIREMENTS_PLAN_CODE_REVIEW": "requirement_analyst -> planner -> coder_v1 -> reviewer -> coder_revision -> evaluate final_revision_diff"
        }
    },

    "primary_outcome": {
        "name": "RESOLVED_RATE",
        "evaluator": "benchmark-compatible primary evaluator (RealSandboxRunner.run_benchmark_compatible_lifecycle, methodology v6)",
        "order": "base_commit -> apply agent system-generated patch -> verify applied -> apply hidden test_patch -> run FAIL_TO_PASS/PASS_TO_PASS tests",
        "resolution_rule": "resolved iff ALL fail_to_pass tests pass AND ALL pass_to_pass tests pass (no regressions)",
        "collision_classification_rule": "A test_patch apply failure after a successfully-applied agent patch is classified TEST_PATCH_COLLISION, never AGENT_PATCH_INVALID -- the agent patch's own validity is never retroactively downgraded."
    },

    "robustness_evaluator": {
        "name": "COLLISION_SAFE_RESOLVED_RATE",
        "status": "robustness result, NOT a replacement for the primary result -- reported side by side, never silently promoted",
        "order": "base -> agent patch -> restore ONLY evaluator-owned test_patch files to pristine base -> apply hidden test_patch -> run identical authoritative tests",
        "applies_to": "every run with a non-empty, validly-applying agent patch",
        "sensitivity_rule": "If architecture ordering (which arm ranks highest) changes between primary and collision-safe resolved rate, the report explicitly states the architecture conclusion is evaluator-sensitive."
    },

    "primary_causal_contrasts": [
        {"id": 1, "contrast": "B_PLAN_CODE - A_SINGLE", "question": "Does adding an explicit planning stage improve coding-task success?"},
        {"id": 2, "contrast": "C_PLAN_CODE_REVIEW - B_PLAN_CODE", "question": "Does adding a reviewer + coder-revision loop after planning improve success?"},
        {"id": 3, "contrast": "D_REQUIREMENTS_PLAN_CODE - B_PLAN_CODE", "question": "Does explicit requirement recovery improve performance beyond planning?"},
        {"id": 4, "contrast": "E_REQUIREMENTS_PLAN_CODE_REVIEW - D_REQUIREMENTS_PLAN_CODE", "question": "Does reviewer + revision improve performance after requirement recovery?"}
    ],
    "secondary_contrasts": [
        {"contrast": "C_PLAN_CODE_REVIEW - A_SINGLE"},
        {"contrast": "D_REQUIREMENTS_PLAN_CODE - A_SINGLE"},
        {"contrast": "E_REQUIREMENTS_PLAN_CODE_REVIEW - A_SINGLE"},
        {"contrast": "E_REQUIREMENTS_PLAN_CODE_REVIEW - C_PLAN_CODE_REVIEW"}
    ],
    "exploratory_interaction": {
        "formula": "(E_REQUIREMENTS_PLAN_CODE_REVIEW - D_REQUIREMENTS_PLAN_CODE) - (C_PLAN_CODE_REVIEW - B_PLAN_CODE)",
        "interpretation_note": "Interpret cautiously -- a difference-of-differences with only 12 task-level units."
    },

    "experimental_unit": {
        "unit": "TASK (12 independent task units)",
        "rule": "The 3 repetitions are repeated stochastic observations NESTED inside each task -- 180 runs are NOT 180 independent samples.",
        "aggregation": "For each task x arm, first compute the mean across its 3 repetitions. Then compare arms using the 12 paired task-level values."
    },

    "primary_statistics": {
        "method": "clustered paired bootstrap",
        "resamples": 10000,
        "confidence_level": 0.95,
        "resample_unit": "TASK ID, with replacement",
        "clustering_rule": "When a task is sampled, ALL 3 repetitions are retained for BOTH compared arms (never resampled independently of each other).",
        "report_fields": ["point_estimate", "ci_95_low", "ci_95_high", "ci_crosses_zero"],
        "prohibition": "Do not claim superiority solely from raw aggregate means without the bootstrap CI."
    },

    "small_n_sensitivity": {
        "method": "exact or deterministic paired sign-flip / permutation test on the 12 task-level arm deltas",
        "status": "secondary statistical evidence",
        "prohibition": "Do not replace the pre-registered bootstrap result with whichever method looks more favorable -- both are always reported together."
    },

    "primary_task_metrics_per_arm": [
        "benchmark_compatible_resolved_rate", "collision_safe_resolved_rate", "fail_to_pass_success_rate",
        "pass_to_pass_success_rate", "regression_rate", "empty_patch_no_edit_rate",
        "valid_system_generated_patch_rate", "test_patch_collision_rate"
    ],

    "requirement_planning_metrics": {
        "implicit_requirement_recall": {"threshold": 0.45, "note": "Implementation-specific hints remain excluded from requirement-recovery scoring, per the frozen evaluator's eligible_hidden_requirements filter."},
        "plan_coverage": {"note": "Uses the frozen plan_coverage.py scoring against the flattened PlannerOutput schema."},
        "arms_without_requirement_analyst": "For A/B/C, requirement recovery uses the legitimate candidate statements already defined by the frozen evaluator (coder/coder_revision implementation_notes, planner ACTION/CONSTRAINT items, reviewer issues) -- scoring semantics are never altered during analysis."
    },

    "failure_taxonomy": {
        "categories": [
            "NO_EDIT", "TOOL_BUDGET_SATURATION", "STRUCTURED_OUTPUT_ANOMALY", "INVALID_AGENT_OUTPUT",
            "AGENT_PATCH_INVALID", "TEST_PATCH_COLLISION", "FAIL_TO_PASS_FAILURE", "PASS_TO_PASS_REGRESSION",
            "ENVIRONMENT_FAILURE", "NETWORK_FAILURE_EXHAUSTED", "OTHER_AGENT_FAILURE"
        ],
        "rule": "Multiple applicable diagnostic flags may be preserved, but exactly one PRIMARY terminal status is defined per run. Categories are fixed in advance -- no post-hoc category invention to improve interpretability.",
        "unexplained_evaluator_divergence": {
            "category": "UNEXPLAINED_EVALUATOR_DIVERGENCE",
            "trigger": "primary and collision-safe evaluator results differ despite zero detected file-level overlap (observed once in Phase 2H's development replay, not fully diagnosed)",
            "policy": "preserve both outputs and workspace/test logs; never manually change the score; never retroactively redefine collision detection; report the count separately."
        }
    },

    "tool_budget_analysis": {
        "frozen_limit": 12,
        "report_by_arm": ["mean_tool_turns", "saturation_rate", "zero_edit_after_saturation_rate", "voluntary_no_edit_rate"],
        "report_by_language": ["python", "java"],
        "prohibition": "Do not alter the turn limit under any observed saturation pattern."
    },

    "repository_interaction_metrics_per_arm": [
        "total_repo_tool_calls", "list_tree_calls", "read_file_calls", "search_code_calls",
        "replace_in_file_calls", "create_file_calls", "unique_files_inspected", "unique_files_edited",
        "source_bytes_inspected", "total_repo_tool_latency_ms"
    ],

    "token_cost_metrics_per_arm": [
        "mean_input_tokens_per_run", "mean_output_tokens_per_run", "mean_total_tokens_per_run", "total_tokens",
        "mean_api_cost_per_run", "total_api_cost", "cost_per_resolved_run", "cost_per_collision_safe_resolved_run",
        "resolved_tasks_per_dollar", "resolved_runs_per_100k_tokens"
    ],
    "token_cost_note": "Usage from failed structured-output calls and retries is preserved and included in usage totals -- never discarded.",

    "latency_metrics": {
        "per_arm": ["mean_latency_ms", "median_latency_ms", "p95_latency_ms"],
        "per_stage": ["requirement_analyst", "planner", "coder_v1", "reviewer", "coder_revision"]
    },

    "repeated_run_consistency": {
        "unit": "task x arm, across its 3 repetitions",
        "metrics": ["resolved_outcome_consistency", "changed_file_jaccard", "edit_location_patch_similarity_where_supported", "token_usage_variance", "repo_tool_call_variance"],
        "aggregation": "by arm",
        "interpretation_note": "High consistency is not interpreted as quality by itself -- consistently failing is still failure."
    },

    "reviewer_effect_analysis": {
        "arms": ["C_PLAN_CODE_REVIEW", "E_REQUIREMENTS_PLAN_CODE_REVIEW"],
        "preserved_artifacts": ["coder_v1_patch", "reviewer_findings", "coder_revision_patch", "final_evaluated_patch"],
        "metrics": [
            "reviewer_produced_issues", "coder_revision_made_changes", "revision_changed_files",
            "revision_fixed_a_coder_v1_failure", "revision_introduced_a_regression",
            "revision_converted_unresolved_to_resolved", "revision_converted_potentially_resolved_to_unresolved_where_observable"
        ],
        "causal_discipline": "Do not claim review caused an outcome solely because review occurred -- use patch/test evidence (diff comparison + resolution-status comparison between coder_v1 and coder_revision)."
    },

    "requirement_analyst_effect_analysis": {
        "contrasts": ["D_REQUIREMENTS_PLAN_CODE vs B_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW vs C_PLAN_CODE_REVIEW"],
        "metrics": [
            "number_of_implicit_requirements_recovered", "requirement_recall",
            "whether_recovered_requirements_entered_planner_output",
            "whether_they_influenced_edited_files_or_actions",
            "whether_requirement_recovery_coincided_with_success_or_failure"
        ],
        "causal_discipline": "Causal mechanism descriptions are treated as inference unless directly supported by stage artifacts."
    },

    "collision_analysis": {
        "report_per_arm": ["runs_with_hidden_test_patch_overlap", "overlap_count", "overlapping_files", "primary_resolution", "collision_safe_resolution"],
        "prohibition": "Do not remove collision cases from the primary analysis. Do not create a collision-free subset and present it as primary.",
        "architecture_behavior_note": "If an arm modifies test files more frequently than another, this is reported as an observed architecture behavior, since it may itself affect benchmark compatibility."
    },

    "contamination_diagnostic": {
        "mechanism": "existing non-scoring contamination_diagnostic.py, run against the gold patch",
        "classifications": ["LOW", "MEDIUM", "HIGH"],
        "prohibition": "Never changes primary scores.",
        "preregistered_robustness_summary": "A secondary summary excluding HIGH-suspicion runs/tasks is pre-registered and reported as SECONDARY only.",
        "reporting_rule": "If conclusions materially change when HIGH-suspicion cases are excluded, the report explicitly states that public-benchmark contamination may affect the finding."
    },

    "language_difficulty_breakdowns": {
        "status": "EXPLORATORY ONLY",
        "report_by": ["python_vs_java", "low_vs_medium_vs_high", "bug_fix_vs_feature"],
        "prohibition": "Do not make strong statistical claims from subgroup differences -- subgroup sample sizes are small (as few as 3-6 tasks per cell)."
    },

    "infrastructure_failure_policy": {
        "preserve_all_180_scheduled_runs": True,
        "network_retry_policy": "existing bounded policy (3 attempts, 2s/4s backoff) remains frozen, unchanged",
        "prohibition_1": "Do not retry a valid but unfavorable agent outcome.",
        "operational_reporting": "All 180 runs remain visible in run_detail.jsonl regardless of outcome.",
        "pairwise_statistics_rule": "A run that cannot reach agent/evaluator execution due to a pre-defined infrastructure failure unrelated to agent behavior is marked separately and EXCLUDED from paired comparisons for that task/repetition/arm cell -- never silently folded into 'agent failure'.",
        "exclusion_transparency": "Every paired comparison reports exactly how many matched task/repetition observations were usable; exclusions are never hidden."
    },

    "execution_schedule_policy": {
        "source": "results/execution_schedule_v2.json, NOT regenerated",
        "rule": "For every task x repetition block, all five arms run in that block's frozen randomized arm_order. Arms are never batch-run (e.g. all A, then all B)."
    },

    "raw_evidence_preserved_per_run": [
        "task_id", "repository", "language", "difficulty", "task_type", "arm", "repetition",
        "randomized_execution_order", "model", "model_parameters", "every_stage_output",
        "every_raw_structured_output_anomaly", "repo_tool_calls", "tool_turns_used", "saturation_status",
        "coder_workspace_edits", "coder_v1_diff_where_applicable", "reviewer_output",
        "coder_revision_diff_where_applicable", "authoritative_final_system_generated_diff", "patch_sha256",
        "primary_evaluator_output", "robustness_evaluator_output", "collision_telemetry",
        "requirement_recovery", "plan_coverage", "contamination_diagnostic", "tokens_per_stage",
        "cost_per_stage", "latency_per_stage", "retries", "terminal_failure_classification"
    ],
    "raw_evidence_rule": "No final-run artifact may be silently overwritten.",

    "result_artifacts": {
        "directory": "results/final_stage_aware_v2/",
        "files": [
            "analysis_plan.json", "experiment_manifest.json", "run_detail.jsonl", "stage_detail.jsonl",
            "arm_summary.json", "task_summary.json", "language_summary.json", "difficulty_summary.json",
            "failure_analysis.json", "reviewer_analysis.json", "requirement_analysis.json",
            "repo_interaction_analysis.json", "collision_analysis.json", "contamination_analysis.json",
            "bootstrap_comparisons.json", "permutation_comparisons.json", "efficiency_analysis.json"
        ],
        "immutability": "A new, previously-nonexistent directory -- smoke results (smoke_v2/v2e/v2f/v2g, smoke_v2h_replay) are never overwritten."
    },

    "documentation_targets": ["docs/experiment-log.md", "docs/findings.md"],
    "documentation_rule": "Add a dedicated Track 2 final-results section; keep environment-development findings, smoke findings, and final held-out findings clearly separated. Track 1 conclusions are never rewritten.",

    "core_questions": [
        "Does planning improve repository-task success over a single grounded coder?",
        "Does a review + revision loop improve performance beyond planning?",
        "Does explicit requirement recovery improve performance beyond planning?",
        "Does review remain useful after explicit requirement recovery?",
        "Which architecture has the highest benchmark-compatible resolved rate?",
        "Which architecture has the highest collision-safe resolved rate?",
        "Are those winners statistically distinguishable?",
        "Which architecture provides the best success-per-dollar and success-per-token efficiency?",
        "Do multi-stage architectures reduce regressions?",
        "Do they improve implicit-requirement recall?",
        "Does improved requirement recall actually translate to more resolved tasks?",
        "Do additional stages increase or reduce repository browsing?",
        "Does Java show greater tool-budget saturation than Python?",
        "Do reviewer revisions repair more mistakes than they introduce?",
        "Are results sensitive to hidden-test collisions?",
        "Are conclusions sensitive to HIGH contamination-suspicion cases?",
        "Does any additional stage clearly earn its complexity?"
    ],

    "no_mid_benchmark_changes": [
        "prompts", "schemas", "model", "temperature", "tool limit", "repo tools", "edit tools",
        "retry policy", "task dataset", "hidden requirements", "requirement threshold",
        "evaluator ordering", "collision-safe evaluator", "contamination diagnostic", "repetitions",
        "execution schedule", "statistical analysis plan"
    ],
    "bug_discovery_policy": "If a bug is discovered mid-benchmark: preserve affected runs, document it, do NOT silently patch and continue as though nothing happened. Determine whether the experiment can remain valid under the predefined infrastructure-failure policy before any code change, and any code change happens only AFTER the scheduled runs affected by the bug are fully accounted for.",

    "stop_condition_report_items": [
        "execution success count / 180", "infrastructure failures", "agent failure breakdown",
        "primary arm-level result table", "collision-safe arm-level table", "four primary causal contrasts",
        "95% paired bootstrap intervals", "permutation/sign-flip sensitivity results",
        "statistically supported winner, if any", "language/difficulty exploratory results",
        "requirement-recovery results", "planning-coverage results", "reviewer-revision results",
        "collision rate and evaluator sensitivity", "contamination robustness",
        "repo-tool/saturation findings", "token usage and total API cost", "cost per resolved task",
        "latency comparison", "repeated-run consistency", "strongest unexpected finding",
        "whether each additional stage earned its complexity", "limitations",
        "full test-suite result after execution", "all final artifact paths",
        "single recommended follow-up experiment"
    ]
}

payload = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode("utf-8")
plan_sha256 = hashlib.sha256(payload).hexdigest()
plan["final_analysis_plan_sha256"] = plan_sha256

ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
(ANALYSIS_DIR / "final_analysis_plan.json").write_text(json.dumps(plan, indent=2))
print(f"Wrote {ANALYSIS_DIR / 'final_analysis_plan.json'}")
print(f"final_analysis_plan_sha256 = {plan_sha256}")

md_lines = [
    "# Track 2 Phase 3 — Final Analysis Plan (Pre-Registered)",
    "",
    f"**Frozen.** SHA256 of the canonical JSON form (before this hash field was appended): `{plan_sha256}`",
    "",
    "This plan is frozen BEFORE the first Benchmark V2 LLM call. It may not be modified based on observed",
    "results. An implementation bug discovered later is documented and fixed in code without changing the",
    "statistical question asked.",
    "",
    "## Frozen experiment",
    "- Benchmark V2: 12 tasks (6 Python / 6 Java; 4 low / 4 medium / 4 high; 9 bug_fix / 3 feature)",
    "- 5 arms x 3 repetitions = 180 runs, 540 expected model-stage calls",
    "- Execution schedule: `results/execution_schedule_v2.json` (unchanged, not regenerated)",
    "- Methodology: `methodology_manifest_v6.json` (SHA256 `ce31bdae0cc598213b14a4afff852ab9b25ca3a8f24dc85662fdb0e49571816e`)",
    "- Repo-tool turn limit: 12 (frozen, not raised even on saturation)",
    "- Requirement-recovery threshold: 0.45",
    "",
    "## Primary outcome",
    "**RESOLVED_RATE** via the benchmark-compatible primary evaluator: base → agent system-generated patch →",
    "verify → hidden test_patch → FAIL_TO_PASS/PASS_TO_PASS tests. A `TEST_PATCH_COLLISION` never relabels a",
    "successfully-applied agent patch as `AGENT_PATCH_INVALID`.",
    "",
    "## Robustness evaluator",
    "**COLLISION_SAFE_RESOLVED_RATE**, reported side by side with the primary rate — never a replacement, never",
    "silently promoted. If arm ranking differs between the two, the report states the conclusion is",
    "evaluator-sensitive.",
    "",
    "## Primary causal contrasts (pre-registered)",
    "1. B − A: does planning help?",
    "2. C − B: does review+revision help after planning?",
    "3. D − B: does requirement recovery help beyond planning?",
    "4. E − D: does review+revision help after requirement recovery?",
    "",
    "## Secondary contrasts",
    "C−A, D−A, E−A, E−C, and the exploratory interaction (E−D) − (C−B), interpreted cautiously.",
    "",
    "## Experimental unit",
    "The **task** (12 independent units). 3 repetitions are nested stochastic observations, never treated as",
    "180 independent samples. Task×arm means are computed first; arms are compared via the 12 paired",
    "task-level values.",
    "",
    "## Primary statistics",
    "Clustered paired bootstrap: 10,000 resamples of TASK IDs (with replacement, retaining all 3 repetitions",
    "for both compared arms), 95% CI. Point estimate + CI + zero-crossing reported for every contrast. Raw",
    "aggregate means alone never justify a superiority claim.",
    "",
    "## Small-N sensitivity",
    "A deterministic paired sign-flip/permutation test on the 12 task-level deltas — secondary evidence only,",
    "never substituted for the bootstrap result based on which looks more favorable.",
    "",
    "## Failure taxonomy (fixed in advance)",
    "NO_EDIT, TOOL_BUDGET_SATURATION, STRUCTURED_OUTPUT_ANOMALY, INVALID_AGENT_OUTPUT, AGENT_PATCH_INVALID,",
    "TEST_PATCH_COLLISION, FAIL_TO_PASS_FAILURE, PASS_TO_PASS_REGRESSION, ENVIRONMENT_FAILURE,",
    "NETWORK_FAILURE_EXHAUSTED, OTHER_AGENT_FAILURE, plus UNEXPLAINED_EVALUATOR_DIVERGENCE (pre-registered per",
    "Phase 2H's one unresolved development case). No post-hoc category invention.",
    "",
    "## Result artifacts",
    "New immutable directory `results/final_stage_aware_v2/` — 17 files including run_detail.jsonl,",
    "stage_detail.jsonl, arm/task/language/difficulty summaries, failure/reviewer/requirement/repo-interaction/",
    "collision/contamination analyses, bootstrap/permutation comparisons, and an efficiency analysis. Smoke",
    "results are never overwritten.",
    "",
    "## 17 core questions",
] + [f"{i+1}. {q}" for i, q in enumerate(plan["core_questions"])] + [
    "",
    "## No mid-benchmark changes",
    "Once the first final-benchmark LLM call occurs, prompts/schemas/model/temperature/tool limit/repo tools/",
    "edit tools/retry policy/task dataset/hidden requirements/requirement threshold/evaluator ordering/",
    "collision-safe evaluator/contamination diagnostic/repetitions/execution schedule/statistical analysis",
    "plan are all frozen. A discovered bug is documented, not silently patched.",
]
(ANALYSIS_DIR / "final_analysis_plan.md").write_text("\n".join(md_lines) + "\n")
print(f"Wrote {ANALYSIS_DIR / 'final_analysis_plan.md'}")
