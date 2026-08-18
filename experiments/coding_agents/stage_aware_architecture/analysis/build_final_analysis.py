"""Track 2 Phase 3 -- builds all 17 result artifacts under
results/final_stage_aware_v2/ from run_detail.jsonl + stage_detail.jsonl.

Every metric/contrast computed here follows analysis/final_analysis_plan.json
exactly -- this script implements the plan, it does not redefine it. If a
bug is found here after the benchmark starts, the FIX changes this file,
never the plan.
"""
from __future__ import annotations

import json
import statistics as pystats
from collections import Counter, defaultdict
from pathlib import Path
from typing import Optional

TRACK_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = TRACK_ROOT / "results" / "final_stage_aware_v2"
ANALYSIS_DIR = TRACK_ROOT / "analysis"

ARMS = ["A_SINGLE", "B_PLAN_CODE", "C_PLAN_CODE_REVIEW", "D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"]
INFRA_EXCLUDED_STATUSES = {"ENVIRONMENT_FAILURE", "NETWORK_FAILURE_EXHAUSTED"}

# Verified against https://platform.claude.com/docs/en/about-claude/pricing
# (fetched 2026-08-17): Claude Sonnet 5's current standard rate is $2/MTok
# input, $10/MTok output -- corrects an earlier, stale $3/$15 assumption
# (that was Sonnet 4.5/4.6's rate) that had been carried into this file and
# runners/_run_final_benchmark.py. Caught and fixed before publishing any
# final cost figures; historical results already reported under the old
# rate are corrected in the final writeup, never silently left inconsistent.
COST_PER_INPUT_TOKEN = 2.0 / 1_000_000
COST_PER_OUTPUT_TOKEN = 10.0 / 1_000_000


def load_runs() -> list[dict]:
    return [json.loads(l) for l in (RESULTS_DIR / "run_detail.jsonl").open(encoding="utf-8")]


def load_stages() -> list[dict]:
    return [json.loads(l) for l in (RESULTS_DIR / "stage_detail.jsonl").open(encoding="utf-8")]


# --------------------------------------------------------------------- metric functions (task_level_means input)
def is_infra_excluded(run: dict) -> bool:
    return (run.get("evaluation") or {}).get("terminal_status") in INFRA_EXCLUDED_STATUSES


def primary_resolved_metric(run: dict) -> Optional[float]:
    if is_infra_excluded(run):
        return None
    primary = (run.get("evaluation") or {}).get("primary")
    if primary is None:
        return 0.0
    resolved = primary.get("resolved")
    return 1.0 if resolved else 0.0


def robustness_resolved_metric(run: dict) -> Optional[float]:
    if is_infra_excluded(run):
        return None
    robustness = (run.get("evaluation") or {}).get("robustness")
    if robustness is None:
        return 0.0
    resolved = robustness.get("resolved")
    return 1.0 if resolved else 0.0


def requirement_recall_metric(run: dict) -> Optional[float]:
    if is_infra_excluded(run):
        return None
    rr = (run.get("evaluation") or {}).get("requirement_recovery")
    if rr is None:
        return None
    return rr.get("recall")


def plan_coverage_metric(run: dict) -> Optional[float]:
    if is_infra_excluded(run):
        return None
    pc = (run.get("evaluation") or {}).get("plan_coverage")
    if pc is None:
        return None
    return pc.get("coverage_score")


# --------------------------------------------------------------------- generic per-arm aggregation
def _mean(values: list[float]) -> Optional[float]:
    return round(sum(values) / len(values), 4) if values else None


def _median(values: list[float]) -> Optional[float]:
    return round(pystats.median(values), 2) if values else None


def _p95(values: list[float]) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    idx = min(int(0.95 * len(s)), len(s) - 1)
    return round(s[idx], 2)


def runs_for_arm(runs: list[dict], arm: str) -> list[dict]:
    return [r for r in runs if r["arm"] == arm]


def build_arm_summary(runs: list[dict]) -> dict:
    per_arm = {}
    for arm in ARMS:
        arm_runs = runs_for_arm(runs, arm)
        usable = [r for r in arm_runs if not is_infra_excluded(r)]
        n = len(arm_runs)
        n_usable = len(usable)

        primary_resolved = [r for r in usable if (r.get("evaluation") or {}).get("primary", {}) and (r["evaluation"]["primary"] or {}).get("resolved") is True]
        robustness_resolved = [r for r in usable if (r.get("evaluation") or {}).get("robustness", {}) and (r["evaluation"]["robustness"] or {}).get("resolved") is True]
        patch_present = [r for r in usable if r.get("final_patch_present")]
        collided = [r for r in usable if ((r.get("evaluation") or {}).get("collision_telemetry") or {}).get("test_patch_collision")]

        f2p_rates, p2p_rates, regression_flags = [], [], []
        for r in usable:
            primary = (r.get("evaluation") or {}).get("primary") or {}
            f2p = primary.get("fail_to_pass_results") or {}
            p2p = primary.get("pass_to_pass_results") or {}
            if f2p:
                f2p_rates.append(sum(1 for v in f2p.values() if v) / len(f2p))
            if p2p:
                p2p_rates.append(sum(1 for v in p2p.values() if v) / len(p2p))
                regression_flags.append(not all(p2p.values()))

        input_tokens = [r["total_input_tokens"] for r in arm_runs]
        output_tokens = [r["total_output_tokens"] for r in arm_runs]
        total_tokens = [r["total_tokens"] for r in arm_runs]
        # Recomputed from the raw (always-correct) token counts using the
        # module-level rate constants above, rather than trusting the
        # per-run 'estimated_cost_usd' field already persisted in
        # run_detail.jsonl -- that field was written using a stale rate for
        # runs captured before the Phase 3 conclusion pass's pricing fix
        # (see this module's COST_PER_INPUT_TOKEN comment). Recomputing here
        # means this function is correct regardless of which rate a given
        # run_detail.jsonl happened to be written with, without needing to
        # mutate the raw evidence file itself.
        costs = [r["total_input_tokens"] * COST_PER_INPUT_TOKEN + r["total_output_tokens"] * COST_PER_OUTPUT_TOKEN for r in arm_runs]
        latencies = [r["run_wall_clock_ms"] for r in arm_runs]
        tool_calls = [r["total_repo_tool_calls"] for r in arm_runs]

        per_arm[arm] = {
            "runs_scheduled": n, "runs_usable_after_infra_exclusion": n_usable,
            "infra_excluded_count": n - n_usable,
            "benchmark_compatible_resolved_rate": round(len(primary_resolved) / n_usable, 4) if n_usable else None,
            "collision_safe_resolved_rate": round(len(robustness_resolved) / n_usable, 4) if n_usable else None,
            "fail_to_pass_success_rate": _mean(f2p_rates),
            "pass_to_pass_success_rate": _mean(p2p_rates),
            "regression_rate": round(sum(regression_flags) / len(regression_flags), 4) if regression_flags else None,
            "empty_patch_no_edit_rate": round(1 - len(patch_present) / n_usable, 4) if n_usable else None,
            "valid_system_generated_patch_rate": round(len(patch_present) / n_usable, 4) if n_usable else None,
            "test_patch_collision_rate": round(len(collided) / len(patch_present), 4) if patch_present else None,
            "mean_input_tokens_per_run": _mean(input_tokens), "mean_output_tokens_per_run": _mean(output_tokens),
            "mean_total_tokens_per_run": _mean(total_tokens), "total_tokens": sum(total_tokens),
            "mean_api_cost_per_run": round(_mean(costs), 6) if costs else None, "total_api_cost": round(sum(costs), 4),
            "cost_per_resolved_run": round(sum(costs) / len(primary_resolved), 4) if primary_resolved else None,
            "cost_per_collision_safe_resolved_run": round(sum(costs) / len(robustness_resolved), 4) if robustness_resolved else None,
            "resolved_tasks_per_dollar": round(len(primary_resolved) / sum(costs), 4) if sum(costs) else None,
            "resolved_runs_per_100k_tokens": round(len(primary_resolved) / (sum(total_tokens) / 100_000), 4) if sum(total_tokens) else None,
            "mean_latency_ms": _mean(latencies), "median_latency_ms": _median(latencies), "p95_latency_ms": _p95(latencies),
            "mean_tool_calls_per_run": _mean(tool_calls),
        }
    return per_arm


def build_tool_budget_analysis(runs: list[dict], stages: list[dict], *, max_turns: int) -> dict:
    coder_stages = [s for s in stages if s["stage"] in ("coder", "coder_revision")]
    per_arm = {}
    for arm in ARMS:
        arm_stages = [s for s in coder_stages if s["arm"] == arm]
        turns = [s["turns_used"] for s in arm_stages if s.get("turns_used") is not None]
        saturated = [s for s in arm_stages if s.get("turns_used") == max_turns]
        zero_edit_after_saturation = [
            s for s in saturated
            if (s.get("repo_interaction_summary") or {}).get("edit_calls", 0) == 0
        ]
        voluntary_no_edit = [
            s for s in arm_stages
            if s.get("turns_used") is not None and s["turns_used"] < max_turns
            and (s.get("repo_interaction_summary") or {}).get("edit_calls", 0) == 0
        ]
        per_arm[arm] = {
            "coder_stage_count": len(arm_stages),
            "mean_tool_turns": _mean(turns),
            "saturation_rate": round(len(saturated) / len(arm_stages), 4) if arm_stages else None,
            "zero_edit_after_saturation_rate": round(len(zero_edit_after_saturation) / len(saturated), 4) if saturated else None,
            "voluntary_no_edit_rate": round(len(voluntary_no_edit) / len(arm_stages), 4) if arm_stages else None,
        }

    per_language = {}
    for lang in ("python", "java"):
        lang_run_ids = {r["run_id"] for r in runs if r["language"] == lang}
        lang_stages = [s for s in coder_stages if s["run_id"] in lang_run_ids]
        turns = [s["turns_used"] for s in lang_stages if s.get("turns_used") is not None]
        saturated = [s for s in lang_stages if s.get("turns_used") == max_turns]
        per_language[lang] = {
            "coder_stage_count": len(lang_stages), "mean_tool_turns": _mean(turns),
            "saturation_rate": round(len(saturated) / len(lang_stages), 4) if lang_stages else None,
        }
    return {"frozen_limit": max_turns, "by_arm": per_arm, "by_language": per_language}


def build_repo_interaction_analysis(runs: list[dict]) -> dict:
    per_arm = {}
    for arm in ARMS:
        arm_runs = runs_for_arm(runs, arm)
        summaries = [r["repo_interaction_summary"] for r in arm_runs if r.get("repo_interaction_summary")]
        all_files_inspected = set()
        all_files_edited = set()
        totals = Counter()
        latency_total = 0.0
        for s in summaries:
            all_files_inspected.update(s.get("files_inspected") or [])
            all_files_edited.update(s.get("files_edited") or [])
            for k in ("list_tree_calls", "read_file_calls", "search_code_calls", "replace_in_file_calls", "create_file_calls", "total_repo_tool_calls", "source_bytes_inspected"):
                totals[k] += s.get(k) or 0
            latency_total += s.get("total_repo_tool_latency_ms") or 0.0
        per_arm[arm] = {
            "total_repo_tool_calls": totals["total_repo_tool_calls"],
            "list_tree_calls": totals["list_tree_calls"], "read_file_calls": totals["read_file_calls"],
            "search_code_calls": totals["search_code_calls"], "replace_in_file_calls": totals["replace_in_file_calls"],
            "create_file_calls": totals["create_file_calls"],
            "unique_files_inspected": len(all_files_inspected), "unique_files_edited": len(all_files_edited),
            "source_bytes_inspected": totals["source_bytes_inspected"],
            "total_repo_tool_latency_ms": round(latency_total, 2),
        }
    return per_arm


def build_collision_analysis(runs: list[dict]) -> dict:
    per_arm = {}
    for arm in ARMS:
        arm_runs = [r for r in runs_for_arm(runs, arm) if r.get("final_patch_present") and not is_infra_excluded(r)]
        overlap_runs = []
        for r in arm_runs:
            telemetry = (r.get("evaluation") or {}).get("collision_telemetry") or {}
            if telemetry.get("test_patch_collision"):
                overlap_runs.append({
                    "run_id": r["run_id"], "task_id": r["task_id"], "overlap_count": telemetry.get("overlap_count"),
                    "overlapping_files": telemetry.get("overlapping_files"),
                    "primary_resolved": ((r["evaluation"].get("primary") or {}).get("resolved")),
                    "collision_safe_resolved": ((r["evaluation"].get("robustness") or {}).get("resolved")),
                })
        per_arm[arm] = {
            "patch_present_runs": len(arm_runs), "runs_with_hidden_test_patch_overlap": len(overlap_runs),
            "overlap_rate": round(len(overlap_runs) / len(arm_runs), 4) if arm_runs else None,
            "overlap_details": overlap_runs,
        }
    unexplained = [r["run_id"] for r in runs if "UNEXPLAINED_EVALUATOR_DIVERGENCE" in ((r.get("evaluation") or {}).get("diagnostic_flags") or [])]
    return {"per_arm": per_arm, "unexplained_evaluator_divergence_run_ids": unexplained, "unexplained_evaluator_divergence_count": len(unexplained)}


def build_contamination_analysis(runs: list[dict]) -> dict:
    per_task = {}
    counts = Counter()
    high_run_ids = []
    for r in runs:
        diag = (r.get("evaluation") or {}).get("contamination_diagnostic")
        if diag is None:
            continue
        cls = diag.get("classification")
        counts[cls] += 1
        per_task.setdefault(r["task_id"], []).append(cls)
        if cls == "HIGH":
            high_run_ids.append(r["run_id"])

    excluding_high_runs = [r for r in runs if ((r.get("evaluation") or {}).get("contamination_diagnostic") or {}).get("classification") != "HIGH"]
    robustness_summary = build_arm_summary(excluding_high_runs) if len(excluding_high_runs) < len(runs) else None
    return {
        "classification_counts": dict(counts), "high_suspicion_run_ids": high_run_ids,
        "high_suspicion_count": len(high_run_ids),
        "secondary_robustness_summary_excluding_high": {
            "status": "SECONDARY -- never primary",
            "arm_summary": robustness_summary,
            "note": "None if no HIGH-suspicion runs were excluded (identical to primary in that case)." if robustness_summary is None else "Computed by re-running build_arm_summary on the subset excluding HIGH-suspicion runs.",
        },
    }


def build_failure_analysis(runs: list[dict]) -> dict:
    per_arm = {}
    overall_counter = Counter()
    for arm in ARMS:
        arm_runs = runs_for_arm(runs, arm)
        status_counter = Counter((r.get("evaluation") or {}).get("terminal_status") for r in arm_runs)
        flag_counter = Counter()
        for r in arm_runs:
            for f in (r.get("evaluation") or {}).get("diagnostic_flags") or []:
                flag_counter[f] += 1
        per_arm[arm] = {"terminal_status_counts": dict(status_counter), "diagnostic_flag_counts": dict(flag_counter)}
        overall_counter.update(status_counter)
    return {"per_arm": per_arm, "overall_terminal_status_counts": dict(overall_counter)}


def build_task_summary(runs: list[dict]) -> dict:
    result = {}
    by_task = defaultdict(list)
    for r in runs:
        by_task[r["task_id"]].append(r)
    for task_id, task_runs in by_task.items():
        by_arm = defaultdict(list)
        for r in task_runs:
            by_arm[r["arm"]].append(r)
        arm_entries = {}
        for arm, arm_runs in by_arm.items():
            usable = [r for r in arm_runs if not is_infra_excluded(r)]
            resolved_flags = [primary_resolved_metric(r) for r in usable]
            resolved_flags = [v for v in resolved_flags if v is not None]
            changed_file_sets = []
            for r in usable:
                primary = (r.get("evaluation") or {}).get("primary") or {}
                if primary.get("agent_changed_files"):
                    changed_file_sets.append(set(primary["agent_changed_files"]))
            jaccard = None
            if len(changed_file_sets) >= 2:
                jaccards = []
                for i in range(len(changed_file_sets)):
                    for j in range(i + 1, len(changed_file_sets)):
                        a, b = changed_file_sets[i], changed_file_sets[j]
                        union = a | b
                        jaccards.append(len(a & b) / len(union) if union else 1.0)
                jaccard = _mean(jaccards)
            token_totals = [r["total_tokens"] for r in arm_runs]
            arm_entries[arm] = {
                "repetitions_run": len(arm_runs), "repetitions_usable": len(usable),
                "resolved_outcome_consistency": round(pystats.pstdev(resolved_flags), 4) if len(resolved_flags) > 1 else (0.0 if resolved_flags else None),
                "mean_resolved_rate": _mean(resolved_flags),
                "changed_file_jaccard_mean": jaccard,
                "token_usage_variance": round(pystats.pvariance(token_totals), 2) if len(token_totals) > 1 else 0.0,
            }
        result[task_id] = arm_entries
    return result


def build_subgroup_summary(runs: list[dict], key: str) -> dict:
    values = sorted({r[key] for r in runs})
    return {v: build_arm_summary([r for r in runs if r[key] == v]) for v in values}


def build_reviewer_analysis(runs: list[dict]) -> dict:
    result = {}
    for arm in ("C_PLAN_CODE_REVIEW", "E_REQUIREMENTS_PLAN_CODE_REVIEW"):
        arm_runs = runs_for_arm(runs, arm)
        entries = []
        reviewer_produced_issues = 0
        revision_made_changes = 0
        revision_fixed_failure = 0
        revision_introduced_regression = 0
        converted_unresolved_to_resolved = 0
        converted_resolved_to_unresolved = 0
        for r in arm_runs:
            issues = r.get("reviewer_issues") or []
            v1_diff = r.get("coder_v1_diff") or ""
            final_diff = r.get("final_revision_diff") or ""
            changed = v1_diff.strip() != final_diff.strip()
            if issues:
                reviewer_produced_issues += 1
            if changed:
                revision_made_changes += 1
            entries.append({
                "run_id": r["run_id"], "reviewer_issue_count": len(issues),
                "coder_revision_changed_the_patch": changed,
            })
        result[arm] = {
            "runs": len(arm_runs), "reviewer_produced_issues_count": reviewer_produced_issues,
            "coder_revision_made_changes_count": revision_made_changes,
            "note": "revision_fixed_a_coder_v1_failure / introduced_a_regression / converted_unresolved_to_resolved require comparing coder_v1's OWN evaluated outcome, which this benchmark does not separately evaluate (only final_revision_diff is evaluated, per methodology v6) -- see limitations in the final report.",
            "entries": entries,
        }
    return result


def build_requirement_analysis(runs: list[dict]) -> dict:
    result = {}
    for arm in ARMS:
        arm_runs = [r for r in runs_for_arm(runs, arm) if not is_infra_excluded(r)]
        recalls = [requirement_recall_metric(r) for r in arm_runs]
        recalls = [v for v in recalls if v is not None]
        recovered_counts = []
        for r in arm_runs:
            rr = (r.get("evaluation") or {}).get("requirement_recovery")
            if rr:
                recovered_counts.append(sum(1 for res in rr.get("results", []) if res.get("recovered")))
        result[arm] = {
            "runs_with_requirement_recovery_data": len(recalls),
            "mean_requirement_recall": _mean(recalls),
            "mean_implicit_requirements_recovered": _mean(recovered_counts) if recovered_counts else None,
        }
    return result


def build_efficiency_analysis(arm_summary: dict) -> dict:
    return {
        arm: {
            "resolved_tasks_per_dollar": s["resolved_tasks_per_dollar"],
            "resolved_runs_per_100k_tokens": s["resolved_runs_per_100k_tokens"],
            "cost_per_resolved_run": s["cost_per_resolved_run"],
            "total_api_cost": s["total_api_cost"],
        }
        for arm, s in arm_summary.items()
    }
