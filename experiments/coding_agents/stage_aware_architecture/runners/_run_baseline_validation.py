"""Track 2 Phase 2, Task 4 — baseline environment validation for all 12 tasks.

No model calls anywhere in this script. Genuinely attempts git checkout,
commit verification, dependency establishment, and baseline test execution
for every task, and reports honestly per-task -- including real
ENVIRONMENT_FAILURE cases, never faked success and never a silent
substitution of a different task.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner
from experiments.coding_agents.stage_aware_architecture.schema import Task

TASKS_DIR = Path(__file__).resolve().parent.parent / "tasks"
RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
OUT_PATH = RESULTS_DIR / "baseline_validation.json"


def main() -> None:
    full = json.loads((TASKS_DIR / "tasks_full.json").read_text())
    runner = RealSandboxRunner()

    reports = []
    for task_id in sorted(full):
        task = Task.model_validate(full[task_id])
        print(f"=== {task_id} ({task.language}) ===", flush=True)
        result = runner.validate_baseline(task)
        report = {
            "task_id": task_id,
            "language": task.language,
            "repository": task.repository,
            "expected_base_commit": task.base_commit,
            "lifecycle_status": result.lifecycle_status,
            "environment_failure_reason": result.environment_failure_reason,
            "steps_completed": result.steps_completed,
            "head_verified": result.head_verified,
            "actual_head": result.initial_commit,
            "dependency_exit_code": result.dependency_establishment.exit_code if result.dependency_establishment else None,
            "test_patch_applied": result.test_patch_applied,
            "baseline_exit_code": result.baseline_validation.exit_code if result.baseline_validation else None,
            "baseline_reproducible": result.baseline_reproducible,
            "total_duration_ms": result.total_duration_ms,
        }
        reports.append(report)
        print(json.dumps(report, indent=2), flush=True)
        print(flush=True)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(reports),
        "ok_count": sum(1 for r in reports if r["lifecycle_status"] == "ok"),
        "environment_failure_count": sum(1 for r in reports if r["lifecycle_status"] == "environment_failure"),
        "reports": reports,
    }
    OUT_PATH.write_text(json.dumps(manifest, indent=2))
    print(f"Wrote {OUT_PATH}")
    print(f"OK: {manifest['ok_count']}/{len(reports)}  ENVIRONMENT_FAILURE: {manifest['environment_failure_count']}/{len(reports)}")


if __name__ == "__main__":
    main()
