"""Track 2 Phase 3 -- THE final held-out 180-run Benchmark V2 execution.

Reuses runners/_run_smoke_execution_v4.py's run_one_arm (already
task-agnostic, already validated across Phase 2F/2G/2H's real smoke runs)
for the LLM-facing agentic pipeline. This module adds only what's new for
Phase 3: iterating the frozen execution_schedule_v2.json in its exact
randomized block order, evaluating every run through BOTH methodology v6
evaluators (primary benchmark-compatible + collision-safe robustness),
computing collision telemetry / requirement recovery / plan coverage /
contamination diagnostic for every run, and classifying a terminal failure
status per the frozen failure taxonomy.

NO MID-BENCHMARK CHANGES: once main() starts, nothing about model, prompts,
schemas, tool limit, retry policy, task dataset, threshold, evaluator
ordering, or this analysis plan may change (see analysis/final_analysis_plan.json).
All 180 scheduled runs are preserved regardless of individual outcome.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = TRACK_ROOT / "results" / "final_stage_aware_v2"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.agents import coder as coder_module  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.agents.llm_client import (  # noqa: E402
    FROZEN_MODEL,
    MAX_TOKENS,
)
from experiments.coding_agents.stage_aware_architecture.evaluators import (  # noqa: E402
    collision_telemetry,
    contamination_diagnostic,
    plan_coverage as plan_coverage_mod,
    requirement_recovery,
)
from experiments.coding_agents.stage_aware_architecture.evaluators.plan_coverage import files_touched_by_patch  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners import arms as arms_module  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners import repo_tools  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners import sandbox as sandbox_module  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners._run_smoke_execution_v4 import (  # noqa: E402
    ARM_STAGES,
    run_one_arm,
)
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.schema import Task  # noqa: E402

# Verified against https://platform.claude.com/docs/en/about-claude/pricing
# (2026-08-17): Sonnet 5's current standard rate, $2/$10 per MTok
# input/output -- NOT the $3/$15 Sonnet 4.5/4.6-era rate this constant used
# before the Phase 3 conclusion pass caught and corrected it.
COST_PER_INPUT_TOKEN = 2.0 / 1_000_000
COST_PER_OUTPUT_TOKEN = 10.0 / 1_000_000


def _result_summary(result) -> dict:
    d = {
        "lifecycle_status": result.lifecycle_status,
        "environment_failure_reason": result.environment_failure_reason,
        "agent_patch_apply_status": result.agent_patch_apply_status,
        "agent_patch_apply_error": result.agent_patch_apply_error,
        "test_patch_apply_status": result.test_patch_apply_status,
        "test_patch_apply_error": result.test_patch_apply_error,
        "test_execution_status": result.test_execution_status,
        "fail_to_pass_results": result.fail_to_pass_results,
        "pass_to_pass_results": result.pass_to_pass_results,
        "resolved": result.resolved,
        "failure_classification": result.failure_classification,
        "total_duration_ms": result.total_duration_ms,
    }
    if hasattr(result, "restored_files"):
        d["restored_files"] = result.restored_files
    if hasattr(result, "agent_changed_files"):
        d["agent_changed_files"] = result.agent_changed_files
    if hasattr(result, "agent_patch_sha256"):
        d["agent_patch_sha256"] = result.agent_patch_sha256
    if hasattr(result, "network_retry_log"):
        d["network_retry_log"] = result.network_retry_log
    return d


class _FakeArmRunForRecovery:
    def __init__(self, stage_records):
        class _SR:
            pass
        self.stage_runs = []
        for s in stage_records:
            if not s["ok"] or s["output"] is None:
                continue
            sr = _SR()
            sr.stage = s["stage"]
            sr.output = s["output"].model_dump()
            self.stage_runs.append(sr)


def classify_terminal_status(*, all_stages_ok, final_patch, primary_eval, robustness_eval, telemetry, coder_stage_records, max_turns):
    """The ONE place a run's failure taxonomy classification happens --
    fixed categories, defined BEFORE this benchmark started (see
    analysis/final_analysis_plan.json's failure_taxonomy). Returns
    (primary_status, diagnostic_flags)."""
    flags: list[str] = []

    if not all_stages_ok:
        flags.append("STRUCTURED_OUTPUT_ANOMALY")
        return "STRUCTURED_OUTPUT_ANOMALY", flags

    patch_present = bool(final_patch and final_patch.strip())
    if not patch_present:
        saturated = any((s.get("usage") or {}).get("turns") == max_turns for s in coder_stage_records)
        if saturated:
            flags.append("TOOL_BUDGET_SATURATION")
            return "TOOL_BUDGET_SATURATION", flags
        flags.append("NO_EDIT")
        return "NO_EDIT", flags

    if primary_eval is None:
        flags.append("OTHER_AGENT_FAILURE")
        return "OTHER_AGENT_FAILURE", flags

    fc = primary_eval.get("failure_classification")
    if fc == "AGENT_PATCH_INVALID":
        flags += ["AGENT_PATCH_INVALID", "INVALID_AGENT_OUTPUT"]
        return "AGENT_PATCH_INVALID", flags
    if fc == "TEST_PATCH_COLLISION":
        flags.append("TEST_PATCH_COLLISION")
        return "TEST_PATCH_COLLISION", flags
    if fc == "ENVIRONMENT_FAILURE":
        retry_log = primary_eval.get("network_retry_log") or []
        exhausted_transient = (
            len(retry_log) >= sandbox_module.GIT_NETWORK_RETRY_MAX_ATTEMPTS
            and all(a.get("classification") == "transient_network" for a in retry_log)
        )
        reason = (primary_eval.get("environment_failure_reason") or "").lower()
        if exhausted_transient or "resolve host" in reason or "network" in reason:
            flags.append("NETWORK_FAILURE_EXHAUSTED")
            return "NETWORK_FAILURE_EXHAUSTED", flags
        flags.append("ENVIRONMENT_FAILURE")
        return "ENVIRONMENT_FAILURE", flags

    divergence = (
        robustness_eval is not None
        and primary_eval.get("resolved") != robustness_eval.get("resolved")
        and not telemetry.get("test_patch_collision")
    )
    if divergence:
        flags.append("UNEXPLAINED_EVALUATOR_DIVERGENCE")

    if primary_eval.get("resolved") is True:
        return "RESOLVED", flags

    f2p = primary_eval.get("fail_to_pass_results") or {}
    p2p = primary_eval.get("pass_to_pass_results") or {}
    status = None
    if f2p and not all(f2p.values()):
        flags.append("FAIL_TO_PASS_FAILURE")
        status = "FAIL_TO_PASS_FAILURE"
    if p2p and not all(p2p.values()):
        flags.append("PASS_TO_PASS_REGRESSION")
        status = status or "PASS_TO_PASS_REGRESSION"
    if status is None:
        flags.append("OTHER_AGENT_FAILURE")
        status = "OTHER_AGENT_FAILURE"
    return status, flags


def evaluate_run_final(task: Task, stage_records: list[dict], final_patch: str | None, sandbox: RealSandboxRunner) -> dict:
    all_stages_ok = bool(stage_records) and all(s["ok"] for s in stage_records)
    coder_like = [s for s in stage_records if s["stage"] in ("coder", "coder_revision")]
    evaluation = {
        "patch_present": bool(final_patch and final_patch.strip()),
        "primary": None, "robustness": None, "collision_telemetry": None,
        "requirement_recovery": None, "plan_coverage": None, "contamination_diagnostic": None,
        "terminal_status": None, "diagnostic_flags": [],
    }

    if not evaluation["patch_present"]:
        status, flags = classify_terminal_status(
            all_stages_ok=all_stages_ok, final_patch=final_patch, primary_eval=None, robustness_eval=None,
            telemetry={}, coder_stage_records=coder_like, max_turns=coder_module.MAX_TOOL_ITERATIONS,
        )
        evaluation["terminal_status"] = status
        evaluation["diagnostic_flags"] = flags
        return evaluation

    primary = sandbox.run_benchmark_compatible_lifecycle(task, final_patch)
    robustness = sandbox.run_collision_safe_robustness_lifecycle(task, final_patch)
    primary_d = _result_summary(primary)
    robustness_d = _result_summary(robustness)
    evaluation["primary"] = primary_d
    evaluation["robustness"] = robustness_d

    hidden_test_patch_files = files_touched_by_patch(task.hidden.test_patch)
    telemetry = collision_telemetry.compute_collision_telemetry(
        agent_changed_files=primary.agent_changed_files, hidden_test_patch_files=hidden_test_patch_files,
        primary_result=primary_d, collision_safe_result=robustness_d,
    )
    evaluation["collision_telemetry"] = telemetry

    hidden_reqs = requirement_recovery.eligible_hidden_requirements(task.task_id)
    fake_run = _FakeArmRunForRecovery(stage_records)
    rec_results = requirement_recovery.score_requirement_recovery(hidden_reqs, fake_run)
    evaluation["requirement_recovery"] = {
        "threshold_used": requirement_recovery.MATCH_THRESHOLD,
        "eligible_hidden_requirement_count": len(hidden_reqs),
        "recall": requirement_recovery.recall(rec_results),
        "results": [r.model_dump() for r in rec_results],
    }

    planner_stage = next((s for s in stage_records if s["stage"] == "planner" and s["ok"]), None)
    if planner_stage is not None:
        coverage = plan_coverage_mod.score_plan_coverage(
            planner_stage["output"],
            required_files=plan_coverage_mod.files_touched_by_patch(task.hidden.gold_patch),
            required_actions=task.hidden.implicit_requirements,
            required_tests=task.hidden.fail_to_pass_tests,
            known_constraints=task.hidden.behavioral_constraints,
        )
        evaluation["plan_coverage"] = coverage.model_dump()

    diag = contamination_diagnostic.diagnose(task.task_id, final_patch, task.hidden.gold_patch)
    evaluation["contamination_diagnostic"] = {
        "classification": diag.classification, "overall_suspicion_score": diag.overall_suspicion_score,
    }

    status, flags = classify_terminal_status(
        all_stages_ok=all_stages_ok, final_patch=final_patch, primary_eval=primary_d, robustness_eval=robustness_d,
        telemetry=telemetry, coder_stage_records=coder_like, max_turns=coder_module.MAX_TOOL_ITERATIONS,
    )
    evaluation["terminal_status"] = status
    evaluation["diagnostic_flags"] = flags
    return evaluation


def _backup_prior_evidence():
    targets = ["run_detail.jsonl", "stage_detail.jsonl"]
    existing = [RESULTS_DIR / t for t in targets if (RESULTS_DIR / t).exists() and (RESULTS_DIR / t).stat().st_size > 0]
    if not existing:
        return
    backup_dir = RESULTS_DIR / f"prior_run_backup_{int(time.time())}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for f in existing:
        f.rename(backup_dir / f.name)
    print(f"Backed up prior final-benchmark evidence to {backup_dir}")


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    _backup_prior_evidence()

    schedule = json.loads((TRACK_ROOT / "results" / "execution_schedule_v2.json").read_text())
    assert schedule["schedule_sha256"] == "a963a0c8a6a2ebcdf63ddc4a6784789e3c452aa2a7de8e3b4368f884d78e8a87", "execution schedule hash mismatch -- refusing to run against a non-frozen schedule"

    task_records = json.loads((TRACK_ROOT / "tasks" / "tasks_v2.json").read_text())
    tasks = {tid: Task.model_validate(t) for tid, t in task_records.items()}
    assert len(tasks) == 12

    sandbox = RealSandboxRunner(keep_workspace_on_error=False)
    anomalies = []
    run_details = []

    run_detail_f = (RESULTS_DIR / "run_detail.jsonl").open("w", encoding="utf-8")
    stage_detail_f = (RESULTS_DIR / "stage_detail.jsonl").open("w", encoding="utf-8")

    total_blocks = len(schedule["blocks"])
    run_index = 0
    for block_idx, block in enumerate(schedule["blocks"]):
        task_id = block["task_id"]
        repetition = block["repetition"]
        arm_order = block["arm_order"]
        task = tasks[task_id]

        for position, arm_id in enumerate(arm_order):
            run_index += 1
            run_id = f"{task_id}-rep{repetition}-{arm_id}-{run_index:04d}"
            print(f"=== [{run_index}/180] block {block_idx + 1}/{total_blocks} pos{position} {run_id} ===", flush=True)
            t0 = time.perf_counter()

            stage_records, final_patch, coder_v1_diff, final_revision_diff, workspace_retry_log = run_one_arm(
                task, arm_id, run_id=run_id, sandbox=sandbox, anomalies=anomalies,
            )
            run_wall_ms = round((time.perf_counter() - t0) * 1000, 2)

            evaluation = evaluate_run_final(task, stage_records, final_patch, sandbox)

            total_input_tokens = sum((s["usage"] or {}).get("input_tokens") or 0 for s in stage_records)
            total_output_tokens = sum((s["usage"] or {}).get("output_tokens") or 0 for s in stage_records)
            total_tool_calls = sum(len(s.get("tool_calls") or []) for s in stage_records)
            all_tool_calls = [tc for s in stage_records for tc in (s.get("tool_calls") or [])]
            repo_interaction_summary = repo_tools.summarize_tool_calls(all_tool_calls)
            run_cost_usd = round(total_input_tokens * COST_PER_INPUT_TOKEN + total_output_tokens * COST_PER_OUTPUT_TOKEN, 6)

            coder_v1_patch = next((s["output"].patch for s in stage_records if s["stage"] == "coder" and s["ok"]), None)
            coder_revision_patch = next((s["output"].patch for s in stage_records if s["stage"] == "coder_revision" and s["ok"]), None)
            reviewer_issues = next((s["output"].issues for s in stage_records if s["stage"] == "reviewer" and s["ok"]), None)

            run_record = {
                "run_id": run_id, "task_id": task_id, "repository": task.repository, "language": task.language,
                "difficulty": task.difficulty, "task_type": task.task_type,
                "arm": arm_id, "repetition": repetition,
                "block_index": block_idx, "position_in_block": position, "arm_order": arm_order,
                "model": FROZEN_MODEL, "max_tokens": MAX_TOKENS, "max_tool_iterations": coder_module.MAX_TOOL_ITERATIONS,
                "stage_call_count": len(stage_records), "expected_stage_call_count": arms_module.CALLS_PER_ARM[arm_id],
                "all_stages_ok": bool(stage_records) and all(s["ok"] for s in stage_records),
                "final_patch_present": bool(final_patch and final_patch.strip()),
                "final_patch": final_patch, "patch_sha256": (evaluation.get("primary") or {}).get("agent_patch_sha256"),
                "coder_v1_patch": coder_v1_patch, "reviewer_issues": reviewer_issues,
                "coder_revision_patch": coder_revision_patch,
                "coder_v1_diff": coder_v1_diff, "final_revision_diff": final_revision_diff,
                "total_input_tokens": total_input_tokens, "total_output_tokens": total_output_tokens,
                "total_tokens": total_input_tokens + total_output_tokens, "estimated_cost_usd": run_cost_usd,
                "total_repo_tool_calls": total_tool_calls, "repo_interaction_summary": repo_interaction_summary,
                "workspace_materialize_retry_log": workspace_retry_log,
                "run_wall_clock_ms": run_wall_ms,
                "evaluation": evaluation,
            }
            run_details.append(run_record)
            run_detail_f.write(json.dumps(run_record) + "\n")
            run_detail_f.flush()

            for s in stage_records:
                stage_tool_calls = s.get("tool_calls") or []
                system_diff = s.get("system_diff")
                usage = s.get("usage") or {}
                stage_input = usage.get("input_tokens") or 0
                stage_output = usage.get("output_tokens") or 0
                stage_record = {
                    "run_id": run_id, "task_id": task_id, "arm": arm_id, "repetition": repetition,
                    "stage": s["stage"], "ok": s["ok"], "upstream_stage_outputs": s["upstream"],
                    "output": s["output"].model_dump() if s["ok"] and s["output"] is not None else None,
                    "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
                    "estimated_cost_usd": round(stage_input * COST_PER_INPUT_TOKEN + stage_output * COST_PER_OUTPUT_TOKEN, 6),
                    "latency_ms": usage.get("latency_ms"), "turns_used": usage.get("turns"),
                    "tool_calls": [tc.model_dump() for tc in stage_tool_calls],
                    "repo_interaction_summary": repo_tools.summarize_tool_calls(stage_tool_calls) if stage_tool_calls else None,
                    "system_diff": system_diff.model_dump() if system_diff is not None else None,
                }
                stage_detail_f.write(json.dumps(stage_record) + "\n")
            stage_detail_f.flush()

            status = evaluation.get("terminal_status")
            resolved = (evaluation.get("primary") or {}).get("resolved")
            robust_resolved = (evaluation.get("robustness") or {}).get("resolved")
            print(f"    stages={len(stage_records)}/{arms_module.CALLS_PER_ARM[arm_id]} status={status} "
                  f"primary_resolved={resolved} robustness_resolved={robust_resolved} "
                  f"tool_calls={total_tool_calls} tokens={total_input_tokens}+{total_output_tokens} "
                  f"cost=${run_cost_usd:.4f} wall_ms={run_wall_ms:.0f}", flush=True)

    run_detail_f.close()
    stage_detail_f.close()
    (RESULTS_DIR / "anomalies.json").write_text(json.dumps(anomalies, indent=2))
    print(f"\n=== FINAL BENCHMARK EXECUTION DONE: {len(run_details)} runs, {len(anomalies)} anomalies ===")


if __name__ == "__main__":
    main()
