"""Track 2 Phase 2, Task 7/9 — freeze the final run design and the matched
randomized execution schedule, BEFORE any future benchmark call.

12 tasks x 5 arms x 3 repetitions = 180 task runs. For each (task, repetition)
block, the five arm names are shuffled with a single Random instance seeded
once and consumed in a fixed (task_id, repetition) iteration order, so the
whole 180-run schedule is exactly reproducible from the seed alone -- the
same discipline as Track 1's Experiment 2D held-out schedule
(experiments/economic_agent/2d_selective_memory -- see
results/final_heldout/execution_schedule.json there for the pattern).

This script does NOT invoke any arm, any model, or any sandbox -- it only
writes and hashes the schedule.
"""
from __future__ import annotations

import hashlib
import json
import random
import time
from pathlib import Path

TASKS_DIR = Path(__file__).resolve().parent.parent / "tasks"
RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
SCHEDULE_PATH = RESULTS_DIR / "execution_schedule.json"

# Frozen once, here. Never regenerated with a different seed for this dataset.
EXPERIMENT_SEED = 20260814
ARMS = ["A_SINGLE", "B_PLAN_CODE", "C_PLAN_CODE_REVIEW", "D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"]
REPETITIONS = 3

# Estimated model-stage call counts per arm (Phase 1 architecture: A=coder only;
# B/D add one upstream stage; C/E add a reviewer on top of B/D).
CALLS_PER_ARM = {
    "A_SINGLE": 1,
    "B_PLAN_CODE": 2,
    "C_PLAN_CODE_REVIEW": 3,
    "D_REQUIREMENTS_PLAN_CODE": 3,
    "E_REQUIREMENTS_PLAN_CODE_REVIEW": 4,
}


def build_schedule() -> dict:
    task_ids = sorted(json.loads((TASKS_DIR / "tasks_full.json").read_text()))
    if len(task_ids) != 12:
        raise ValueError(f"expected 12 tasks, got {len(task_ids)}")

    rng = random.Random(EXPERIMENT_SEED)
    blocks = []
    for task_id in task_ids:
        for repetition in range(REPETITIONS):
            arm_order = ARMS.copy()
            rng.shuffle(arm_order)
            blocks.append({"task_id": task_id, "repetition": repetition, "arm_order": arm_order})

    calls_per_task_repetition = sum(CALLS_PER_ARM.values())  # 1+2+3+3+4 = 13
    total_calls = calls_per_task_repetition * len(task_ids) * REPETITIONS

    return {
        "experiment": "track2-stage-aware",
        "phase": "2",
        "experiment_seed": EXPERIMENT_SEED,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(task_ids),
        "arms": ARMS,
        "repetitions": REPETITIONS,
        "total_task_runs": len(task_ids) * len(ARMS) * REPETITIONS,
        "calls_per_arm": CALLS_PER_ARM,
        "calls_per_task_repetition": calls_per_task_repetition,
        "estimated_total_model_calls": total_calls,
        "blocks": blocks,
    }


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    schedule = build_schedule()
    payload = json.dumps(schedule, sort_keys=True, separators=(",", ":"))
    schedule["schedule_sha256"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    SCHEDULE_PATH.write_text(json.dumps(schedule, indent=2))
    print(f"Wrote {len(schedule['blocks'])} blocks ({schedule['total_task_runs']} task runs) to {SCHEDULE_PATH}")
    print(f"Estimated total model calls: {schedule['estimated_total_model_calls']}")
    print(f"Schedule sha256: {schedule['schedule_sha256']}")


if __name__ == "__main__":
    main()
