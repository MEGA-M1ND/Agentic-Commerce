"""Experiment 2D Phase 3 — build and freeze the matched-block execution
schedule BEFORE any held-out mission touches an agent or retrieval arm.

Uses the experiment_seed already frozen in config.yaml's run_matrix block
(20260813) — not a new seed invented for this phase. For each of the 20
missions x 3 repetitions (60 matched blocks), the 5 arm names are shuffled
with a single Random instance seeded once and consumed in a fixed
(mission_id, repetition) iteration order, so the whole 300-run schedule is
exactly reproducible from the seed alone.
"""
from __future__ import annotations

import hashlib
import json
import random
import time

from app.config import REPO_ROOT

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
HELDOUT_PATH = EXP_DIR / "data" / "heldout_missions_v1.json"
RESULTS_DIR = REPO_ROOT / "results" / "final_heldout"
SCHEDULE_PATH = RESULTS_DIR / "execution_schedule.json"

EXPERIMENT_SEED = 20260813  # from config.yaml's run_matrix.experiment_seed
ARMS = ["A_STATIC_2C", "B_FULL_MEMORY", "C_SEMANTIC_TOP3", "D_RELEVANCE_X_SUPPORT", "E_THRESHOLD_GATED"]
REPETITIONS = 3


def build_schedule() -> dict:
    missions = json.loads(HELDOUT_PATH.read_text())["missions"]
    mission_ids = sorted(m["mission_id"] for m in missions)
    rng = random.Random(EXPERIMENT_SEED)

    blocks = []
    for mission_id in mission_ids:
        for repetition in range(REPETITIONS):
            arm_order = ARMS.copy()
            rng.shuffle(arm_order)
            blocks.append({"mission_id": mission_id, "repetition": repetition, "arm_order": arm_order})

    schedule = {
        "experiment": "2D",
        "phase": "3",
        "experiment_seed": EXPERIMENT_SEED,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mission_count": len(mission_ids),
        "arms": ARMS,
        "repetitions": REPETITIONS,
        "total_mission_runs": len(mission_ids) * REPETITIONS * len(ARMS),
        "blocks": blocks,
    }
    return schedule


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    schedule = build_schedule()
    payload = json.dumps(schedule, sort_keys=True, separators=(",", ":"))
    schedule["schedule_sha256"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    SCHEDULE_PATH.write_text(json.dumps(schedule, indent=2))
    print(f"Wrote {len(schedule['blocks'])} blocks ({schedule['total_mission_runs']} runs) to {SCHEDULE_PATH}")
    print(f"Schedule sha256: {schedule['schedule_sha256']}")


if __name__ == "__main__":
    main()
