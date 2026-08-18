"""Track 2 Phase 2H, Task 5 -- offline replay of Phase 2G's system-generated
patches through the two new evaluators.

ZERO LLM calls. Uses only the already-collected Phase 2G smoke artifacts
(results/smoke_v2g/run_detail.jsonl) and real git/network operations
(fetching the real pylint/mockito base_commit checkouts) -- exactly the
same kind of I/O the evaluators always did, just never touching the
coding-agent pipeline itself.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
SMOKE_V2G_DIR = TRACK_ROOT / "results" / "smoke_v2g"
OUT_DIR = TRACK_ROOT / "results" / "smoke_v2h_replay"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.evaluators import collision_telemetry  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.evaluators.plan_coverage import files_touched_by_patch  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.schema import Task  # noqa: E402


def _result_summary(result) -> dict:
    """A compact, JSON-safe summary of either evaluator result dataclass."""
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
    return d


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    task_manifest = json.loads((TRACK_ROOT / "results" / "smoke_v2" / "smoke_task_manifest.json").read_text())
    tasks = {tid: Task.model_validate(t) for tid, t in task_manifest["tasks"].items()}

    runs = [json.loads(l) for l in (SMOKE_V2G_DIR / "run_detail.jsonl").open(encoding="utf-8")]
    non_empty_runs = [r for r in runs if r.get("final_patch_present")]
    print(f"Replaying {len(non_empty_runs)}/{len(runs)} Phase 2G runs with a non-empty system-generated patch. Zero LLM calls.")

    sandbox = RealSandboxRunner()
    replay_records = []

    for r in non_empty_runs:
        task = tasks[r["task_id"]]
        agent_patch = r["final_patch"]
        run_id = r["run_id"]
        print(f"=== replaying {run_id} ===", flush=True)
        t0 = time.perf_counter()

        primary = sandbox.run_benchmark_compatible_lifecycle(task, agent_patch)
        robustness = sandbox.run_collision_safe_robustness_lifecycle(task, agent_patch)

        hidden_test_patch_files = files_touched_by_patch(task.hidden.test_patch)
        telemetry = collision_telemetry.compute_collision_telemetry(
            agent_changed_files=primary.agent_changed_files,
            hidden_test_patch_files=hidden_test_patch_files,
            primary_result=_result_summary(primary),
            collision_safe_result=_result_summary(robustness),
        )

        record = {
            "run_id": run_id, "task_id": r["task_id"], "arm": r["arm"],
            "phase_2g_evaluation": {
                "apply_check_ok": (r.get("evaluation") or {}).get("apply_check_ok"),
                "patch_applied": (r.get("evaluation") or {}).get("patch_applied"),
                "resolved": (r.get("evaluation") or {}).get("resolved"),
                "transport_defect_reason": (r.get("evaluation") or {}).get("transport_defect_reason"),
            },
            "collision_telemetry": telemetry,
            "replay_wall_clock_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
        replay_records.append(record)
        was_blocked_in_2g = bool((r.get("evaluation") or {}).get("transport_defect_reason"))
        print(
            f"    2G: apply_check_ok={record['phase_2g_evaluation']['apply_check_ok']} "
            f"patch_applied={record['phase_2g_evaluation']['patch_applied']} "
            f"blocked={was_blocked_in_2g} | "
            f"2H primary: agent={primary.agent_patch_apply_status} test_patch={primary.test_patch_apply_status} "
            f"class={primary.failure_classification} resolved={primary.resolved} | "
            f"2H robustness: agent={robustness.agent_patch_apply_status} test_patch={robustness.test_patch_apply_status} "
            f"restored={robustness.restored_files} resolved={robustness.resolved} | "
            f"collision={telemetry['test_patch_collision']} overlap={telemetry['overlapping_files']}",
            flush=True,
        )

    (OUT_DIR / "replay_detail.jsonl").write_text("\n".join(json.dumps(rec) for rec in replay_records) + "\n")

    summary = {
        "schema_version": "track2-phase2h-offline-replay-v1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "results/smoke_v2g/run_detail.jsonl -- zero new LLM calls made producing this replay",
        "total_patches_replayed": len(replay_records),
        "collision_count": sum(1 for rec in replay_records if rec["collision_telemetry"]["test_patch_collision"]),
        "previously_blocked_in_2g_count": sum(1 for rec in replay_records if rec["phase_2g_evaluation"]["transport_defect_reason"]),
        "primary_resolved_count": sum(1 for rec in replay_records if rec["collision_telemetry"]["primary_result"]["resolved"]),
        "robustness_resolved_count": sum(1 for rec in replay_records if rec["collision_telemetry"]["collision_safe_result"]["resolved"]),
        "primary_test_patch_collision_count": sum(
            1 for rec in replay_records if rec["collision_telemetry"]["primary_result"]["failure_classification"] == "TEST_PATCH_COLLISION"
        ),
        "records": replay_records,
    }
    (OUT_DIR / "replay_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nWrote {OUT_DIR / 'replay_detail.jsonl'} and {OUT_DIR / 'replay_summary.json'}")
    print(f"=== PHASE 2H OFFLINE REPLAY DONE: {len(replay_records)} patches replayed, "
          f"{summary['collision_count']} collisions, {summary['previously_blocked_in_2g_count']} previously blocked in 2G ===")


if __name__ == "__main__":
    main()
