"""Track 2 Phase 2D, Tasks 3-9 -- the smoke execution runner.

This is the FIRST script in Track 2 to invoke a real coding-agent
architecture (real Anthropic API calls through agents/*.py). Everything
upstream of this (Phases 1, 2, 2B, 2C) was zero-LLM-call environment/dataset
engineering.

10 runs: {smoke-py-pylint-7993, smoke-java-mockito-3167} x
{A_SINGLE, B_PLAN_CODE, C_PLAN_CODE_REVIEW, D_REQUIREMENTS_PLAN_CODE,
E_REQUIREMENTS_PLAN_CODE_REVIEW} x 1 repetition. Neither task is part of
Benchmark V2 -- see tasks/_build_smoke_tasks.py's SMOKE_ONLY marking.

Per-stage error isolation: each stage call (requirement_analyst/planner/
coder/reviewer) is individually wrapped so a structured-output anomaly in
one stage is recorded (stage, run_id, exception repr -- which for a pydantic
ValidationError includes the offending value per field) and that RUN is
marked an agent failure, without crashing the rest of the 10-run sweep. No
retry beyond llm_client.py's existing network-level bounded retry is added
here.

Patch validation and evaluation reuse the SAME RealSandboxRunner used for
every gold-round-trip qualification throughout this project --
run_full_lifecycle(task, patch) already does patch parse/apply-check/apply/
diff-capture/sha256/test-execution in one call.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
import uuid
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
SMOKE_DIR = TRACK_ROOT / "results" / "smoke_v2"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.agents.coder import run_coder  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.agents.llm_client import (  # noqa: E402
    FROZEN_MODEL,
    MAX_TOKENS,
    StructuredOutputAnomaly,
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
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.schema import Task  # noqa: E402

ARM_STAGES = {
    "A_SINGLE": ["coder"],
    "B_PLAN_CODE": ["planner", "coder"],
    "C_PLAN_CODE_REVIEW": ["planner", "coder", "reviewer"],
    "D_REQUIREMENTS_PLAN_CODE": ["requirement_analyst", "planner", "coder"],
    "E_REQUIREMENTS_PLAN_CODE_REVIEW": ["requirement_analyst", "planner", "coder", "reviewer"],
}
EXPECTED_STAGE_CALLS = {"A_SINGLE": 1, "B_PLAN_CODE": 2, "C_PLAN_CODE_REVIEW": 3, "D_REQUIREMENTS_PLAN_CODE": 3, "E_REQUIREMENTS_PLAN_CODE_REVIEW": 4}
ARM_IDS = list(ARM_STAGES.keys())


def _run_stage(stage_name, fn, *args, run_id, task_id, arm, anomalies, **kwargs):
    """Wraps a single stage call. Returns (output_obj_or_None, usage_dict, ok: bool).

    On a StructuredOutputAnomaly (schema validation failure), the underlying
    API call still succeeded and cost real tokens -- `usage` is extracted
    from the exception itself (not lost) and the exact `raw` tool-call dict
    is preserved in the anomaly record, not just the validation error text
    (which pydantic truncates for large field values)."""
    t0 = time.perf_counter()
    try:
        output, usage = fn(*args, **kwargs)
        return output, usage, True
    except StructuredOutputAnomaly as exc:
        anomalies.append({
            "run_id": run_id,
            "task_id": task_id,
            "arm": arm,
            "stage": stage_name,
            "anomaly_type": "StructuredOutputAnomaly",
            "validation_error": str(exc.original)[:2000],
            "raw_response": exc.raw,
            "usage": exc.usage,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        return None, exc.usage, False
    except Exception as exc:  # noqa: BLE001 -- deliberately broad: any OTHER stage failure must not crash the sweep
        anomalies.append({
            "run_id": run_id,
            "task_id": task_id,
            "arm": arm,
            "stage": stage_name,
            "anomaly_type": type(exc).__name__,
            "detail": str(exc)[:4000],
            "traceback": traceback.format_exc()[-4000:],
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        })
        return None, {}, False


def run_one_arm(task_visible, arm_id, *, run_id, anomalies):
    """Reimplements arms.py's per-arm sequencing with per-stage error isolation
    (arms.py's own run_arm_X functions let any stage exception propagate and
    kill the whole call -- fine for a single controlled run, not fine for a
    10-run sweep that must survive one bad run)."""
    stage_records = []  # list of dicts: {stage, output, usage, ok}
    req = plan = code = review = None

    if "requirement_analyst" in ARM_STAGES[arm_id]:
        req, usage, ok = _run_stage("requirement_analyst", run_requirement_analyst, task_visible,
                                     run_id=run_id, task_id=task_visible.task_id, arm=arm_id, anomalies=anomalies)
        stage_records.append({"stage": "requirement_analyst", "output": req, "usage": usage, "ok": ok,
                               "upstream": []})
        if not ok:
            return stage_records, None

    if "planner" in ARM_STAGES[arm_id]:
        kwargs = {"requirement_analysis": req} if req is not None else {}
        plan, usage, ok = _run_stage("planner", run_planner, task_visible,
                                      run_id=run_id, task_id=task_visible.task_id, arm=arm_id, anomalies=anomalies,
                                      **kwargs)
        stage_records.append({"stage": "planner", "output": plan, "usage": usage, "ok": ok,
                               "upstream": ["requirement_analyst"] if req is not None else []})
        if not ok:
            return stage_records, None

    # coder always present
    kwargs = {}
    if plan is not None:
        kwargs["plan"] = plan
    if req is not None:
        kwargs["requirement_analysis"] = req
    code, usage, ok = _run_stage("coder", run_coder, task_visible,
                                  run_id=run_id, task_id=task_visible.task_id, arm=arm_id, anomalies=anomalies,
                                  **kwargs)
    upstream = []
    if req is not None:
        upstream.append("requirement_analyst")
    if plan is not None:
        upstream.append("planner")
    stage_records.append({"stage": "coder", "output": code, "usage": usage, "ok": ok, "upstream": upstream})
    if not ok:
        return stage_records, None

    if "reviewer" in ARM_STAGES[arm_id]:
        review, usage, ok = _run_stage("reviewer", run_reviewer, task_visible,
                                        run_id=run_id, task_id=task_visible.task_id, arm=arm_id, anomalies=anomalies,
                                        code=code, plan=plan, requirement_analysis=req)
        upstream = [s for s in ("requirement_analyst", "planner", "coder") if
                    (s == "coder") or (s == "planner" and plan is not None) or (s == "requirement_analyst" and req is not None)]
        stage_records.append({"stage": "reviewer", "output": review, "usage": usage, "ok": ok, "upstream": upstream})
        if not ok:
            return stage_records, None

    return stage_records, code.patch if code is not None else None


def _sandbox_test_dict(sandbox_result):
    d = {}
    if sandbox_result.fail_to_pass_results:
        d.update(sandbox_result.fail_to_pass_results)
    if sandbox_result.pass_to_pass_results:
        d.update(sandbox_result.pass_to_pass_results)
    return d


def evaluate_run(task: Task, stage_records: list[dict], final_patch: str | None, sandbox: RealSandboxRunner):
    """Task 6/8: patch validation + full evaluation pipeline. Returns a dict."""
    evaluation = {
        "patch_present": bool(final_patch and final_patch.strip()),
        "patch_sha256": None,
        "patch_applied": None,
        "patch_apply_error": None,
        "changed_files": None,
        "final_git_diff_present": None,
        "test_execution": None,
        "resolved": None,
        "requirement_recovery": None,
        "plan_coverage": None,
        "contamination_diagnostic": None,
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
        # A fresh-sandbox failure BEFORE the patch was ever attempted (e.g. a
        # transient pip/network hiccup during dependency establishment) is an
        # INFRASTRUCTURE failure, not an agent-level failure -- the model's
        # patch was never even evaluated. Must not be conflated with "the
        # model produced a bad patch" (see Phase 2D Task 6/Task 11 item 5:
        # infrastructure failures tracked separately from agent failures).
        evaluation["infrastructure_failure_reason"] = result.environment_failure_reason
        return evaluation

    if not result.patch_applied:
        evaluation["agent_failure_reason"] = f"patch did not apply to fresh sandbox: {result.patch_apply_error}"
        return evaluation

    f2p = result.fail_to_pass_results or {}
    p2p = result.pass_to_pass_results or {}
    evaluation["test_execution"] = {
        "fail_to_pass_results": f2p,
        "pass_to_pass_results": p2p,
        "all_fail_to_pass_resolved": bool(f2p) and all(f2p.values()),
        "no_regressions": all(p2p.values()) if p2p else True,
    }
    evaluation["resolved"] = evaluation["test_execution"]["all_fail_to_pass_resolved"] and evaluation["test_execution"]["no_regressions"]

    # requirement recovery -- frozen threshold 0.45, hint-excluded (this smoke
    # task has NO audit file since it's disposable and never scored against
    # implementation-specific hints in the first place -- treat every
    # implicit_requirement + behavioral_constraint as eligible, matching how
    # V1/V2's audit treats BEHAVIORAL_REQUIREMENT/CONSTRAINT items; there are
    # no IMPLEMENTATION_SPECIFIC_HINT items authored for smoke tasks at all,
    # so nothing needs excluding).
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
        evaluation["plan_coverage"] = None  # no planner in this arm, or planner failed

    diag = contamination_diagnostic.diagnose(task.task_id, final_patch, task.hidden.gold_patch)
    evaluation["contamination_diagnostic"] = {
        "classification": diag.classification,
        "overall_suspicion_score": diag.overall_suspicion_score,
        "note": "DIAGNOSTIC ONLY -- never read by any scoring path above",
    }
    return evaluation


class _FakeArmRunForRecovery:
    """Adapter: requirement_recovery.score_requirement_recovery expects an
    ArmRunRecord-shaped object with .stage_runs[i].stage/.output (a dict).
    Builds that shape from this runner's own stage_records list without
    needing a full ArmRunRecord (which requires all stages successful)."""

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
    """Phase 2D's own instruction: 'preserve the original smoke evidence'
    before any re-smoke run. Learned the hard way (see
    results/smoke_v2/run1_original_evidence/ from the first fix cycle,
    reconstructed only partially after the fact) -- back these up BEFORE
    opening them in write mode, every time, not just when we remember to."""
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
    task_manifest = json.loads((SMOKE_DIR / "smoke_task_manifest.json").read_text())
    tasks = {tid: Task.model_validate(t) for tid, t in task_manifest["tasks"].items()}

    sandbox = RealSandboxRunner(keep_workspace_on_error=False)
    anomalies = []
    run_details = []
    stage_details = []

    run_detail_f = (SMOKE_DIR / "run_detail.jsonl").open("w", encoding="utf-8")
    stage_detail_f = (SMOKE_DIR / "stage_detail.jsonl").open("w", encoding="utf-8")

    for task_id in sorted(tasks):
        task = tasks[task_id]
        for arm_id in ARM_IDS:
            run_id = f"{task_id}-{arm_id}-{uuid.uuid4().hex[:12]}"
            print(f"=== {run_id} ===", flush=True)
            t0 = time.perf_counter()
            stage_records, final_patch = run_one_arm(task.visible, arm_id, run_id=run_id, anomalies=anomalies)
            run_wall_ms = round((time.perf_counter() - t0) * 1000, 2)

            all_stages_ok = all(s["ok"] for s in stage_records)
            evaluation = None
            if all_stages_ok:
                evaluation = evaluate_run(task, stage_records, final_patch, sandbox)
            else:
                evaluation = {"agent_failure_reason": "one or more stages failed with a structured-output anomaly -- see stage_detail.jsonl / smoke_manifest.json anomalies"}

            total_input_tokens = sum((s["usage"] or {}).get("input_tokens") or 0 for s in stage_records)
            total_output_tokens = sum((s["usage"] or {}).get("output_tokens") or 0 for s in stage_records)

            run_record = {
                "run_id": run_id,
                "task_id": task_id,
                "arm": arm_id,
                "repeat": 0,
                "model": FROZEN_MODEL,
                "max_tokens": MAX_TOKENS,
                "stage_call_count": len(stage_records),
                "expected_stage_call_count": EXPECTED_STAGE_CALLS[arm_id],
                "all_stages_ok": all_stages_ok,
                "final_patch_present": bool(final_patch and final_patch.strip()),
                "final_patch": final_patch,
                "total_input_tokens": total_input_tokens,
                "total_output_tokens": total_output_tokens,
                "total_tokens": total_input_tokens + total_output_tokens,
                "run_wall_clock_ms": run_wall_ms,
                "evaluation": evaluation,
            }
            run_details.append(run_record)
            run_detail_f.write(json.dumps(run_record) + "\n")
            run_detail_f.flush()

            for s in stage_records:
                stage_record = {
                    "run_id": run_id,
                    "task_id": task_id,
                    "arm": arm_id,
                    "stage": s["stage"],
                    "ok": s["ok"],
                    "upstream_stage_outputs": s["upstream"],
                    "output": s["output"].model_dump() if s["ok"] and s["output"] is not None else None,
                    "input_tokens": (s["usage"] or {}).get("input_tokens"),
                    "output_tokens": (s["usage"] or {}).get("output_tokens"),
                    "latency_ms": (s["usage"] or {}).get("latency_ms"),
                }
                stage_details.append(stage_record)
                stage_detail_f.write(json.dumps(stage_record) + "\n")
            stage_detail_f.flush()

            status = "OK" if all_stages_ok else "AGENT_FAILURE(structured-output)"
            resolved = (evaluation or {}).get("resolved")
            print(f"    stages={len(stage_records)}/{EXPECTED_STAGE_CALLS[arm_id]} status={status} "
                  f"patch_applied={(evaluation or {}).get('patch_applied')} resolved={resolved} "
                  f"tokens={total_input_tokens}+{total_output_tokens}", flush=True)

    run_detail_f.close()
    stage_detail_f.close()

    (SMOKE_DIR / "anomalies.json").write_text(json.dumps(anomalies, indent=2))

    print(f"\n=== SMOKE EXECUTION DONE: {len(run_details)} runs, {len(anomalies)} anomalies ===")
    return run_details, stage_details, anomalies


if __name__ == "__main__":
    main()
