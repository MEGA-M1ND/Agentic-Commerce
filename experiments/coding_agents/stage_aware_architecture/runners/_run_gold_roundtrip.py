"""Track 2 Phase 2B, Task 6 — the final qualification gate.

Zero LLM calls anywhere in this script. For every one of the 12 frozen
tasks: fresh sandbox -> exact commit -> evaluator test_patch -> intended
baseline failure -> apply the GOLD patch (never an agent patch, since no
architecture arm is invoked in Phase 2B) -> target tests pass -> regression
tests pass/expected -> destroy sandbox.

Writes results/gold_roundtrip.json with one record per task:
  baseline_failure_reason, baseline_exit_code, gold_patch_applied,
  post_gold_exit_code, fail_to_pass_status, pass_to_pass_status,
  environment_status, qualification_status
qualification_status is one of: READY, ENVIRONMENT_FAILURE,
INVALID_BASELINE, INVALID_GOLD_ROUNDTRIP -- per the Phase 2B brief's
explicit allowed-status list.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = TRACK_ROOT / "tasks"
RESULTS_DIR = TRACK_ROOT / "results"
OUT_PATH = RESULTS_DIR / "gold_roundtrip.json"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.schema import Task  # noqa: E402


def qualify(task_id: str, task: Task, runner: RealSandboxRunner) -> dict:
    print(f"=== {task_id} ({task.language}) -- gold round-trip starting ===", flush=True)
    t0 = time.perf_counter()
    result = runner.run_gold_roundtrip(task)
    elapsed = round(time.perf_counter() - t0, 1)

    record = {
        "task_id": task_id,
        "language": task.language,
        "repository": task.repository,
        "runtime_version_used": result.runtime_version_used,
        "build_tool_used": result.build_tool_used,
        "compatibility_shims_applied": result.compatibility_shims_applied,
        "baseline_exit_code": result.baseline_validation.exit_code if result.baseline_validation else None,
        "baseline_failure_reason": None,
        "baseline_reproducible": result.baseline_reproducible,
        "gold_patch_applied": result.patch_applied,
        "gold_patch_apply_error": result.patch_apply_error,
        "post_gold_exit_code": result.target_test_run.exit_code if result.target_test_run else None,
        "fail_to_pass_results": result.fail_to_pass_results,
        "pass_to_pass_results": result.pass_to_pass_results,
        "fail_to_pass_status": None,
        "pass_to_pass_status": None,
        "baseline_structured_summary": (
            result.baseline_structured_summary.__dict__ if result.baseline_structured_summary else None
        ),
        "post_patch_structured_summary": (
            result.post_patch_structured_summary.__dict__ if result.post_patch_structured_summary else None
        ),
        "environment_status": result.lifecycle_status,
        "environment_failure_reason": result.environment_failure_reason,
        "qualification_status": None,
        "elapsed_seconds": elapsed,
    }

    # ---- classify ----
    if result.lifecycle_status == "environment_failure":
        record["qualification_status"] = "ENVIRONMENT_FAILURE"
        record["baseline_failure_reason"] = result.environment_failure_reason
        print(f"    -> ENVIRONMENT_FAILURE: {result.environment_failure_reason}", flush=True)
        return record

    if not result.baseline_reproducible:
        record["qualification_status"] = "INVALID_BASELINE"
        record["baseline_failure_reason"] = (
            "baseline did not reproduce the intended pre-fix failure (all FAIL_TO_PASS tests already "
            "passed before the gold patch, or the baseline command could not distinguish pass/fail)"
        )
        print(f"    -> INVALID_BASELINE", flush=True)
        return record
    record["baseline_failure_reason"] = "intended FAIL_TO_PASS test(s) failed pre-patch, as expected"

    if not result.patch_applied:
        record["qualification_status"] = "INVALID_GOLD_ROUNDTRIP"
        record["baseline_failure_reason"] = record["baseline_failure_reason"]
        print(f"    -> INVALID_GOLD_ROUNDTRIP: gold patch failed to apply: {result.patch_apply_error}", flush=True)
        return record

    f2p = result.fail_to_pass_results
    p2p = result.pass_to_pass_results
    f2p_ok = bool(f2p) and all(f2p.values())
    p2p_ok = all(p2p.values()) if p2p else True
    record["fail_to_pass_status"] = "all_passed" if f2p_ok else "one_or_more_failed"
    record["pass_to_pass_status"] = "all_passed_or_none_expected" if p2p_ok else "one_or_more_regressed"

    if f2p_ok and p2p_ok:
        record["qualification_status"] = "READY"
        print(f"    -> READY ({elapsed}s)", flush=True)
    else:
        record["qualification_status"] = "INVALID_GOLD_ROUNDTRIP"
        print(f"    -> INVALID_GOLD_ROUNDTRIP: f2p_ok={f2p_ok} p2p_ok={p2p_ok}", flush=True)
    return record


def main() -> None:
    full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
    runner = RealSandboxRunner(keep_workspace_on_error=False)

    task_ids = sorted(full)
    if len(task_ids) != 12:
        raise ValueError(f"expected 12 frozen tasks, found {len(task_ids)}")

    records = []
    for task_id in task_ids:
        task = Task.model_validate(full[task_id])
        record = qualify(task_id, task, runner)
        records.append(record)
        # Flush progress after every task so a long-running sweep is
        # inspectable mid-run, not just at the very end.
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(json.dumps({
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "task_count": len(records),
            "records": records,
        }, indent=2))

    ready = sum(1 for r in records if r["qualification_status"] == "READY")
    print(f"\n=== DONE: {ready}/{len(records)} READY ===", flush=True)
    for r in records:
        print(f"  {r['task_id']:30s} {r['qualification_status']}", flush=True)


if __name__ == "__main__":
    main()
