"""Track 2 Phase 2C, Task 8 -- rebuild the execution schedule for Benchmark
V2, since 2 of V1's 12 task IDs changed (java-jackson-databind-3666 ->
java-dubbo-11781, java-jib-4144 -> java-logstash-14058) and V1's schedule
therefore no longer matches the frozen task set.

Same design as V1 (_build_execution_schedule.py): 12 tasks x 5 arms x 3
repetitions = 180 task runs, one Random instance seeded once, arm order
shuffled per (task_id, repetition) block in a fixed sorted-task-id iteration
order. V1's results/execution_schedule.json is preserved unmodified -- this
writes results/execution_schedule_v2.json.
"""
from __future__ import annotations

import hashlib
import json
import random
import time
from pathlib import Path

TASKS_DIR = Path(__file__).resolve().parent.parent / "tasks"
RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
SCHEDULE_PATH = RESULTS_DIR / "execution_schedule_v2.json"

# Frozen once, here. Distinct from V1's seed (20260814) so there is no
# ambiguity about which schedule a given seed value belongs to -- chosen as
# this benchmark version's freeze date, same convention as V1.
EXPERIMENT_SEED = 20260816
ARMS = ["A_SINGLE", "B_PLAN_CODE", "C_PLAN_CODE_REVIEW", "D_REQUIREMENTS_PLAN_CODE", "E_REQUIREMENTS_PLAN_CODE_REVIEW"]
REPETITIONS = 3

CALLS_PER_ARM = {
    "A_SINGLE": 1,
    "B_PLAN_CODE": 2,
    "C_PLAN_CODE_REVIEW": 3,
    "D_REQUIREMENTS_PLAN_CODE": 3,
    "E_REQUIREMENTS_PLAN_CODE_REVIEW": 4,
}


def build_schedule() -> dict:
    task_ids = sorted(json.loads((TASKS_DIR / "tasks_v2.json").read_text()))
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
        "phase": "2C",
        "benchmark_version": "V2",
        "supersedes": "results/execution_schedule.json (V1, schedule_sha256 829fc44ade8e95e8e8c67cbffebfd29c11fb41076e5c5cd09dc256d551f6b6a4) -- V1 preserved unmodified",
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
