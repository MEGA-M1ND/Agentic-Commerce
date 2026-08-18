"""Track 2 Phase 2C, Task 7 -- final qualification gate for Benchmark V2.

Same zero-LLM-calls discipline as _run_gold_roundtrip.py (V1), reusing its
`qualify()` classifier verbatim, but reading tasks/tasks_v2.json (10
retained + 2 new Java replacements) and writing results/gold_roundtrip_v2.json
-- V1's results/gold_roundtrip.json is never touched.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = TRACK_ROOT / "tasks"
RESULTS_DIR = TRACK_ROOT / "results"
OUT_PATH = RESULTS_DIR / "gold_roundtrip_v2.json"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners._run_gold_roundtrip import qualify  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.schema import Task  # noqa: E402


def main() -> None:
    full = json.loads((TASKS_DIR / "tasks_v2.json").read_text())
    runner = RealSandboxRunner(keep_workspace_on_error=False)

    task_ids = sorted(full)
    if len(task_ids) != 12:
        raise ValueError(f"expected 12 V2 tasks, found {len(task_ids)}")

    records = []
    for task_id in task_ids:
        task = Task.model_validate(full[task_id])
        record = qualify(task_id, task, runner)
        records.append(record)
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(json.dumps({
            "benchmark_version": "V2",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "task_count": len(records),
            "records": records,
        }, indent=2))

    ready = sum(1 for r in records if r["qualification_status"] == "READY")
    print(f"\n=== V2 DONE: {ready}/{len(records)} READY ===", flush=True)
    for r in records:
        print(f"  {r['task_id']:30s} {r['qualification_status']}", flush=True)


if __name__ == "__main__":
    main()
