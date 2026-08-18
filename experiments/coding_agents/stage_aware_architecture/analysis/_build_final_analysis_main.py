"""Track 2 Phase 3 -- driver: reads results/final_stage_aware_v2/run_detail.jsonl
+ stage_detail.jsonl, writes all 17 artifacts. Run once the 180-run sweep
(_run_final_benchmark.py) has completed."""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.agents import coder as coder_module  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.analysis import build_final_analysis as build  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.analysis import final_statistics as stats  # noqa: E402

TRACK_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = TRACK_ROOT / "results" / "final_stage_aware_v2"
ANALYSIS_DIR = TRACK_ROOT / "analysis"

PRIMARY_CONTRASTS = [
    ("B_PLAN_CODE - A_SINGLE", "A_SINGLE", "B_PLAN_CODE"),
    ("C_PLAN_CODE_REVIEW - B_PLAN_CODE", "B_PLAN_CODE", "C_PLAN_CODE_REVIEW"),
    ("D_REQUIREMENTS_PLAN_CODE - B_PLAN_CODE", "B_PLAN_CODE", "D_REQUIREMENTS_PLAN_CODE"),
    ("E_REQUIREMENTS_PLAN_CODE_REVIEW - D_REQUIREMENTS_PLAN_CODE", "D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"),
]
SECONDARY_CONTRASTS = [
    ("C_PLAN_CODE_REVIEW - A_SINGLE", "A_SINGLE", "C_PLAN_CODE_REVIEW"),
    ("D_REQUIREMENTS_PLAN_CODE - A_SINGLE", "A_SINGLE", "D_REQUIREMENTS_PLAN_CODE"),
    ("E_REQUIREMENTS_PLAN_CODE_REVIEW - A_SINGLE", "A_SINGLE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"),
    ("E_REQUIREMENTS_PLAN_CODE_REVIEW - C_PLAN_CODE_REVIEW", "C_PLAN_CODE_REVIEW", "E_REQUIREMENTS_PLAN_CODE_REVIEW"),
]


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build_bootstrap_and_permutation(runs: list[dict], *, metric_fn, metric_name: str) -> dict:
    primary_results = {}
    permutation_results = {}
    for label, arm_a, arm_b in PRIMARY_CONTRASTS + SECONDARY_CONTRASTS:
        bundle = stats.compare_arms(runs, arm_a=arm_a, arm_b=arm_b, metric_fn=metric_fn, contrast_label=label)
        primary_results[label] = {"contrast": label, "arm_a": arm_a, "arm_b": arm_b, "metric": metric_name, "bootstrap": bundle["bootstrap"]}
        permutation_results[label] = {"contrast": label, "arm_a": arm_a, "arm_b": arm_b, "metric": metric_name, "permutation": bundle["permutation"]}

    # exploratory interaction: (E-D) - (C-B)
    means_d = stats.task_level_means(runs, arm="D_REQUIREMENTS_PLAN_CODE", metric_fn=metric_fn)
    means_e = stats.task_level_means(runs, arm="E_REQUIREMENTS_PLAN_CODE_REVIEW", metric_fn=metric_fn)
    means_b = stats.task_level_means(runs, arm="B_PLAN_CODE", metric_fn=metric_fn)
    means_c = stats.task_level_means(runs, arm="C_PLAN_CODE_REVIEW", metric_fn=metric_fn)
    common_tasks = sorted(set(means_d) & set(means_e) & set(means_b) & set(means_c))
    interaction_means_a = {tid: means_c[tid] - means_b[tid] for tid in common_tasks}
    interaction_means_b = {tid: means_e[tid] - means_d[tid] for tid in common_tasks}
    interaction_bootstrap = stats.clustered_paired_bootstrap(interaction_means_a, interaction_means_b)
    interaction_permutation = stats.exact_sign_flip_permutation(interaction_means_a, interaction_means_b)
    label = "interaction: (E-D) - (C-B)"
    primary_results[label] = {"contrast": label, "metric": metric_name, "bootstrap": interaction_bootstrap, "status": "EXPLORATORY -- interpret cautiously"}
    permutation_results[label] = {"contrast": label, "metric": metric_name, "permutation": interaction_permutation, "status": "EXPLORATORY -- interpret cautiously"}

    return primary_results, permutation_results


def main():
    runs = build.load_runs()
    stages = build.load_stages()
    print(f"Loaded {len(runs)} runs, {len(stages)} stage records")

    arm_summary = build.build_arm_summary(runs)
    (RESULTS_DIR / "arm_summary.json").write_text(json.dumps(arm_summary, indent=2))

    task_summary = build.build_task_summary(runs)
    (RESULTS_DIR / "task_summary.json").write_text(json.dumps(task_summary, indent=2))

    language_summary = build.build_subgroup_summary(runs, "language")
    (RESULTS_DIR / "language_summary.json").write_text(json.dumps(language_summary, indent=2))

    difficulty_summary = build.build_subgroup_summary(runs, "difficulty")
    (RESULTS_DIR / "difficulty_summary.json").write_text(json.dumps(difficulty_summary, indent=2))

    failure_analysis = build.build_failure_analysis(runs)
    (RESULTS_DIR / "failure_analysis.json").write_text(json.dumps(failure_analysis, indent=2))

    reviewer_analysis = build.build_reviewer_analysis(runs)
    (RESULTS_DIR / "reviewer_analysis.json").write_text(json.dumps(reviewer_analysis, indent=2))

    requirement_analysis = build.build_requirement_analysis(runs)
    (RESULTS_DIR / "requirement_analysis.json").write_text(json.dumps(requirement_analysis, indent=2))

    repo_interaction_analysis = build.build_repo_interaction_analysis(runs)
    (RESULTS_DIR / "repo_interaction_analysis.json").write_text(json.dumps(repo_interaction_analysis, indent=2))

    tool_budget_analysis = build.build_tool_budget_analysis(runs, stages, max_turns=coder_module.MAX_TOOL_ITERATIONS)
    (RESULTS_DIR / "tool_budget_analysis.json").write_text(json.dumps(tool_budget_analysis, indent=2))

    collision_analysis = build.build_collision_analysis(runs)
    (RESULTS_DIR / "collision_analysis.json").write_text(json.dumps(collision_analysis, indent=2))

    contamination_analysis = build.build_contamination_analysis(runs)
    (RESULTS_DIR / "contamination_analysis.json").write_text(json.dumps(contamination_analysis, indent=2))

    efficiency_analysis = build.build_efficiency_analysis(arm_summary)
    (RESULTS_DIR / "efficiency_analysis.json").write_text(json.dumps(efficiency_analysis, indent=2))

    bootstrap_primary, permutation_primary = build_bootstrap_and_permutation(runs, metric_fn=build.primary_resolved_metric, metric_name="benchmark_compatible_resolved")
    bootstrap_robust, permutation_robust = build_bootstrap_and_permutation(runs, metric_fn=build.robustness_resolved_metric, metric_name="collision_safe_resolved")
    bootstrap_comparisons = {"primary_resolved_rate_contrasts": bootstrap_primary, "collision_safe_resolved_rate_contrasts": bootstrap_robust}
    permutation_comparisons = {"primary_resolved_rate_contrasts": permutation_primary, "collision_safe_resolved_rate_contrasts": permutation_robust}
    (RESULTS_DIR / "bootstrap_comparisons.json").write_text(json.dumps(bootstrap_comparisons, indent=2))
    (RESULTS_DIR / "permutation_comparisons.json").write_text(json.dumps(permutation_comparisons, indent=2))

    # copy the frozen analysis plan verbatim into the results directory
    plan = json.loads((ANALYSIS_DIR / "final_analysis_plan.json").read_text())
    (RESULTS_DIR / "analysis_plan.json").write_text(json.dumps(plan, indent=2))

    experiment_manifest = {
        "schema_version": "track2-final-benchmark-experiment-manifest-v1",
        "phase": "3", "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total_runs": len(runs), "expected_total_runs": 180,
        "methodology_manifest_sha256": "ce31bdae0cc598213b14a4afff852ab9b25ca3a8f24dc85662fdb0e49571816e",
        "analysis_plan_sha256": plan["final_analysis_plan_sha256"],
        "execution_schedule_sha256": "a963a0c8a6a2ebcdf63ddc4a6784789e3c452aa2a7de8e3b4368f884d78e8a87",
        "task_dataset_sha256": "dae9c0069544f5cb952cf10b0773a9665ee82a8f3795c033460efeda7235cf9c",
        "repo_tool_turn_limit": coder_module.MAX_TOOL_ITERATIONS,
        "files": {
            f.name: _sha256_file(f) for f in sorted(RESULTS_DIR.glob("*.json")) if f.name != "experiment_manifest.json"
        },
    }
    (RESULTS_DIR / "experiment_manifest.json").write_text(json.dumps(experiment_manifest, indent=2))

    print("Wrote all analysis artifacts to", RESULTS_DIR)
    print("Files:", sorted(p.name for p in RESULTS_DIR.glob("*.json")))


if __name__ == "__main__":
    main()
