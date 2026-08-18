"""Track 2 Phase 2E, Tasks 8-9 -- the corrected-architecture resmoke runner.

Same 2 SMOKE_ONLY tasks as Phase 2D (smoke-py-pylint-7993,
smoke-java-mockito-3167) -- never Benchmark V2's 12 frozen tasks. Reuses
runners/arms.py's role sequencing logic but reimplements it here with
PER-STAGE error isolation (same discipline as Phase 2D's
_run_smoke_execution.py): a structured-output anomaly or agentic-loop
exhaustion in any one stage must not crash the rest of the 10-run sweep,
and every stage's real usage/tool-call log must be preserved even on
failure.

New in Phase 2E: workspace lifecycle (materialize_readonly/destroy_readonly)
around the coder_v1 -> reviewer -> coder_revision chain, repo-tool-call
capture per coder/coder_revision stage, and evaluating coder_revision.patch
(not coder_v1.patch) for arms C/E.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
import uuid
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
SMOKE_DIR = TRACK_ROOT / "results" / "smoke_v2e"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.agents.coder import (  # noqa: E402
    run_coder,
    run_coder_revision,
)
from experiments.coding_agents.stage_aware_architecture.agents.llm_client import (  # noqa: E402
    AgenticLoopExhausted,
    FROZEN_MODEL,
    MAX_TOKENS,
    StructuredOutputAnomaly,
    validate_or_raise,
)
from experiments.coding_agents.stage_aware_architecture.agents.planner import run_planner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.agents.requirement_analyst import (  # noqa: E402
    run_requirement_analyst,
)
from experiments.coding_agents.stage_aware_architecture.agents.reviewer import run_reviewer  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.evaluators import (  # noqa: E402
    contamination_diagnostic,
    plan_coverage as plan_coverage_mod,
    requirement_recovery,
)
from experiments.coding_agents.stage_aware_architecture.runners import arms as arms_module  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.schema import CoderOutput, Task  # noqa: E402

ARM_STAGES = {
    "A_SINGLE": ["coder"],
    "B_PLAN_CODE": ["planner", "coder"],
    "C_PLAN_CODE_REVIEW": ["planner", "coder", "reviewer", "coder_revision"],
    "D_REQUIREMENTS_PLAN_CODE": ["requirement_analyst", "planner", "coder"],
    "E_REQUIREMENTS_PLAN_CODE_REVIEW": ["requirement_analyst", "planner", "coder", "reviewer", "coder_revision"],
}
ARM_IDS = list(ARM_STAGES.keys())


def _run_simple_stage(stage_name, fn, *args, run_id, task_id, arm, anomalies, **kwargs):
    t0 = time.perf_counter()
    try:
        output, usage = fn(*args, **kwargs)
        return output, usage, True
    except StructuredOutputAnomaly as exc:
        anomalies.append({
            "run_id": run_id, "task_id": task_id, "arm": arm, "stage": stage_name,
            "anomaly_type": "StructuredOutputAnomaly", "validation_error": str(exc.original)[:2000],
            "raw_response": exc.raw, "usage": exc.usage, "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        return None, exc.usage, False
    except Exception as exc:  # noqa: BLE001
        anomalies.append({
            "run_id": run_id, "task_id": task_id, "arm": arm, "stage": stage_name,
            "anomaly_type": type(exc).__name__, "detail": str(exc)[:4000],
            "traceback": traceback.format_exc()[-4000:], "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        return None, {}, False


def _run_coder_stage(stage_name, fn, *args, run_id, task_id, arm, anomalies, **kwargs):
    """coder/coder_revision return (raw_dict, usage, tool_call_log) UNvalidated
    -- validates here (mirrors arms.py) so a StructuredOutputAnomaly still
    carries the accumulated tool_call_log."""
    t0 = time.perf_counter()
    try:
        raw, usage, tool_calls = fn(*args, **kwargs)
    except AgenticLoopExhausted as exc:
        anomalies.append({
            "run_id": run_id, "task_id": task_id, "arm": arm, "stage": stage_name,
            "anomaly_type": "AgenticLoopExhausted", "usage": exc.usage,
            "tool_call_count": len(exc.tool_call_log), "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        return None, exc.usage, [], False
    except Exception as exc:  # noqa: BLE001
        anomalies.append({
            "run_id": run_id, "task_id": task_id, "arm": arm, "stage": stage_name,
            "anomaly_type": type(exc).__name__, "detail": str(exc)[:4000],
            "traceback": traceback.format_exc()[-4000:], "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        return None, {}, [], False

    try:
        output = validate_or_raise(CoderOutput, raw, usage, stage_name)
    except StructuredOutputAnomaly as exc:
        anomalies.append({
            "run_id": run_id, "task_id": task_id, "arm": arm, "stage": stage_name,
            "anomaly_type": "StructuredOutputAnomaly", "validation_error": str(exc.original)[:2000],
            "raw_response": exc.raw, "usage": exc.usage, "tool_call_count": len(tool_calls),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        return None, usage, tool_calls, False
    return output, usage, tool_calls, True


def run_one_arm(task: Task, arm_id: str, *, run_id: str, sandbox: RealSandboxRunner, anomalies: list):
    stage_records = []
    req = plan = coder_v1 = review = None
    workspace, workspace_error = sandbox.materialize_readonly(task.visible)
    if workspace_error is not None:
        anomalies.append({
            "run_id": run_id, "task_id": task.task_id, "arm": arm_id, "stage": "workspace_materialization",
            "anomaly_type": "InfrastructureFailure", "detail": workspace_error, "latency_ms": 0.0,
        })
        return stage_records, None

    try:
        stages = ARM_STAGES[arm_id]

        if "requirement_analyst" in stages:
            req, usage, ok = _run_simple_stage(
                "requirement_analyst", run_requirement_analyst, task.visible,
                run_id=run_id, task_id=task.task_id, arm=arm_id, anomalies=anomalies,
            )
            stage_records.append({"stage": "requirement_analyst", "output": req, "usage": usage, "ok": ok, "upstream": [], "tool_calls": []})
            if not ok:
                return stage_records, None

        if "planner" in stages:
            kwargs = {"requirement_analysis": req} if req is not None else {}
            plan, usage, ok = _run_simple_stage(
                "planner", run_planner, task.visible,
                run_id=run_id, task_id=task.task_id, arm=arm_id, anomalies=anomalies, **kwargs,
            )
            stage_records.append({
                "stage": "planner", "output": plan, "usage": usage, "ok": ok,
                "upstream": ["requirement_analyst"] if req is not None else [], "tool_calls": [],
            })
            if not ok:
                return stage_records, None

        kwargs = {}
        if plan is not None:
            kwargs["plan"] = plan
        if req is not None:
            kwargs["requirement_analysis"] = req
        coder_v1, usage, tool_calls, ok = _run_coder_stage(
            "coder", run_coder, task.visible, workspace=workspace,
            run_id=run_id, task_id=task.task_id, arm=arm_id, anomalies=anomalies, **kwargs,
        )
        upstream = ([("requirement_analyst")] if req is not None else []) + (["planner"] if plan is not None else [])
        stage_records.append({"stage": "coder", "output": coder_v1, "usage": usage, "ok": ok, "upstream": upstream, "tool_calls": tool_calls})
        if not ok:
            return stage_records, None

        if "reviewer" not in stages:
            return stage_records, coder_v1.patch

        review, review_usage, ok = _run_simple_stage(
            "reviewer", run_reviewer, task.visible, code=coder_v1, plan=plan, requirement_analysis=req,
            run_id=run_id, task_id=task.task_id, arm=arm_id, anomalies=anomalies,
        )
        stage_records.append({
            "stage": "reviewer", "output": review, "usage": review_usage, "ok": ok,
            "upstream": upstream + ["coder"], "tool_calls": [],
        })
        if not ok:
            return stage_records, None

        coder_revision, rev_usage, rev_tool_calls, ok = _run_coder_stage(
            "coder_revision", run_coder_revision, task.visible, workspace=workspace,
            coder_v1=coder_v1, review=review, plan=plan, requirement_analysis=req,
            run_id=run_id, task_id=task.task_id, arm=arm_id, anomalies=anomalies,
        )
        stage_records.append({
            "stage": "coder_revision", "output": coder_revision, "usage": rev_usage, "ok": ok,
            "upstream": upstream + ["coder", "reviewer"], "tool_calls": rev_tool_calls,
        })
        if not ok:
            return stage_records, None
        return stage_records, coder_revision.patch
    finally:
        sandbox.destroy_readonly(workspace)


def evaluate_run(task: Task, stage_records: list[dict], final_patch: str | None, sandbox: RealSandboxRunner):
    evaluation = {
        "patch_present": bool(final_patch and final_patch.strip()),
        "patch_sha256": None, "patch_applied": None, "patch_apply_error": None,
        "changed_files": None, "final_git_diff_present": None,
        "test_execution": None, "resolved": None,
        "requirement_recovery": None, "plan_coverage": None, "contamination_diagnostic": None,
    }
    if not evaluation["patch_present"]:
        evaluation["agent_failure_reason"] = "model produced no usable patch (empty/missing) -- preserved as agent failure, not repaired"
        return evaluation

    result = sandbox.run_full_lifecycle(task, final_patch)
    evaluation["patch_sha256"] = result.patch_sha256
    evaluation["patch_applied"] = result.patch_applied
    evaluation["patch_apply_error"] = result.patch_apply_error
    evaluation["changed_files"] = result.changed_files
    evaluation["final_git_diff_present"] = bool(result.final_git_diff and result.final_git_diff.strip())
    evaluation["lifecycle_status"] = result.lifecycle_status
    evaluation["environment_failure_reason"] = result.environment_failure_reason

    if result.lifecycle_status == "environment_failure":
        evaluation["infrastructure_failure_reason"] = result.environment_failure_reason
        return evaluation

    if not result.patch_applied:
        evaluation["agent_failure_reason"] = f"patch did not apply to fresh sandbox: {result.patch_apply_error}"
        return evaluation

    f2p = result.fail_to_pass_results or {}
    p2p = result.pass_to_pass_results or {}
    evaluation["test_execution"] = {
        "fail_to_pass_results": f2p, "pass_to_pass_results": p2p,
        "all_fail_to_pass_resolved": bool(f2p) and all(f2p.values()),
        "no_regressions": all(p2p.values()) if p2p else True,
    }
    evaluation["resolved"] = evaluation["test_execution"]["all_fail_to_pass_resolved"] and evaluation["test_execution"]["no_regressions"]

    hidden_reqs = task.hidden.implicit_requirements + task.hidden.behavioral_constraints
    fake_run = _FakeArmRunForRecovery(stage_records)
    rec_results = requirement_recovery.score_requirement_recovery(hidden_reqs, fake_run)
    evaluation["requirement_recovery"] = {
        "threshold_used": requirement_recovery.MATCH_THRESHOLD,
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
    else:
        evaluation["plan_coverage"] = None

    diag = contamination_diagnostic.diagnose(task.task_id, final_patch, task.hidden.gold_patch)
    evaluation["contamination_diagnostic"] = {
        "classification": diag.classification, "overall_suspicion_score": diag.overall_suspicion_score,
        "note": "DIAGNOSTIC ONLY -- never read by any scoring path above",
    }
    return evaluation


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


def _backup_prior_evidence():
    targets = ["run_detail.jsonl", "stage_detail.jsonl", "anomalies.json"]
    existing = [SMOKE_DIR / t for t in targets if (SMOKE_DIR / t).exists() and (SMOKE_DIR / t).stat().st_size > 0]
    if not existing:
        return
    backup_dir = SMOKE_DIR / f"prior_run_backup_{int(time.time())}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for f in existing:
        f.rename(backup_dir / f.name)
    print(f"Backed up prior smoke evidence to {backup_dir}")


def main():
    SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    _backup_prior_evidence()

    # Reuse Phase 2D's frozen smoke task manifest (same 2 SMOKE_ONLY tasks).
    phase2d_manifest_path = TRACK_ROOT / "results" / "smoke_v2" / "smoke_task_manifest.json"
    task_manifest = json.loads(phase2d_manifest_path.read_text())
    tasks = {tid: Task.model_validate(t) for tid, t in task_manifest["tasks"].items()}

    sandbox = RealSandboxRunner(keep_workspace_on_error=False)
    anomalies = []
    run_details = []

    run_detail_f = (SMOKE_DIR / "run_detail.jsonl").open("w", encoding="utf-8")
    stage_detail_f = (SMOKE_DIR / "stage_detail.jsonl").open("w", encoding="utf-8")

    for task_id in sorted(tasks):
        task = tasks[task_id]
        for arm_id in ARM_IDS:
            run_id = f"{task_id}-{arm_id}-{uuid.uuid4().hex[:12]}"
            print(f"=== {run_id} ===", flush=True)
            t0 = time.perf_counter()
            stage_records, final_patch = run_one_arm(task, arm_id, run_id=run_id, sandbox=sandbox, anomalies=anomalies)
            run_wall_ms = round((time.perf_counter() - t0) * 1000, 2)

            all_stages_ok = bool(stage_records) and all(s["ok"] for s in stage_records)
            if all_stages_ok:
                evaluation = evaluate_run(task, stage_records, final_patch, sandbox)
            else:
                evaluation = {"agent_failure_reason": "one or more stages failed -- see anomalies.json"}

            total_input_tokens = sum((s["usage"] or {}).get("input_tokens") or 0 for s in stage_records)
            total_output_tokens = sum((s["usage"] or {}).get("output_tokens") or 0 for s in stage_records)
            total_tool_calls = sum(len(s.get("tool_calls") or []) for s in stage_records)

            coder_v1_patch = next((s["output"].patch for s in stage_records if s["stage"] == "coder" and s["ok"]), None)
            coder_revision_patch = next((s["output"].patch for s in stage_records if s["stage"] == "coder_revision" and s["ok"]), None)
            reviewer_issues = next((s["output"].issues for s in stage_records if s["stage"] == "reviewer" and s["ok"]), None)

            run_record = {
                "run_id": run_id, "task_id": task_id, "arm": arm_id, "repeat": 0, "model": FROZEN_MODEL,
                "max_tokens": MAX_TOKENS, "stage_call_count": len(stage_records),
                "expected_stage_call_count": arms_module.CALLS_PER_ARM[arm_id],
                "all_stages_ok": all_stages_ok,
                "final_patch_present": bool(final_patch and final_patch.strip()),
                "final_patch": final_patch,
                "coder_v1_patch": coder_v1_patch,
                "reviewer_issues": reviewer_issues,
                "coder_revision_patch": coder_revision_patch,
                "total_input_tokens": total_input_tokens, "total_output_tokens": total_output_tokens,
                "total_tokens": total_input_tokens + total_output_tokens,
                "total_repo_tool_calls": total_tool_calls,
                "run_wall_clock_ms": run_wall_ms,
                "evaluation": evaluation,
            }
            run_details.append(run_record)
            run_detail_f.write(json.dumps(run_record) + "\n")
            run_detail_f.flush()

            for s in stage_records:
                stage_record = {
                    "run_id": run_id, "task_id": task_id, "arm": arm_id, "stage": s["stage"], "ok": s["ok"],
                    "upstream_stage_outputs": s["upstream"],
                    "output": s["output"].model_dump() if s["ok"] and s["output"] is not None else None,
                    "input_tokens": (s["usage"] or {}).get("input_tokens"),
                    "output_tokens": (s["usage"] or {}).get("output_tokens"),
                    "latency_ms": (s["usage"] or {}).get("latency_ms"),
                    "tool_calls": [tc.model_dump() for tc in (s.get("tool_calls") or [])],
                }
                stage_detail_f.write(json.dumps(stage_record) + "\n")
            stage_detail_f.flush()

            status = "OK" if all_stages_ok else "AGENT_FAILURE(anomaly)"
            resolved = (evaluation or {}).get("resolved")
            print(f"    stages={len(stage_records)}/{arms_module.CALLS_PER_ARM[arm_id]} status={status} "
                  f"patch_applied={(evaluation or {}).get('patch_applied')} resolved={resolved} "
                  f"tool_calls={total_tool_calls} tokens={total_input_tokens}+{total_output_tokens}", flush=True)

    run_detail_f.close()
    stage_detail_f.close()
    (SMOKE_DIR / "anomalies.json").write_text(json.dumps(anomalies, indent=2))
    print(f"\n=== PHASE 2E SMOKE EXECUTION DONE: {len(run_details)} runs, {len(anomalies)} anomalies ===")


if __name__ == "__main__":
    main()
