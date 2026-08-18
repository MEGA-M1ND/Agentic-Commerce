"""Track 2 Phase 2D, Task 2 -- qualify the 2 smoke-only environments.

Zero LLM calls. Same gold-round-trip discipline as
_run_gold_roundtrip_v2.py, applied to the 2 disposable SMOKE_ONLY tasks
(never Benchmark V2's 12). Writes results/smoke_v2/smoke_task_manifest.json
(full task records incl. hidden ground truth) and
results/smoke_v2/smoke_environment_manifest.json (qualification evidence) --
never touches tasks/tasks_v2.json or any frozen V1/V2 artifact.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

TRACK_ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = TRACK_ROOT / "tasks"
SMOKE_DIR = TRACK_ROOT / "results" / "smoke_v2"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.runners.sandbox import RealSandboxRunner  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.runners._run_gold_roundtrip import qualify  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.schema import Task  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.tasks._build_smoke_tasks import SMOKE_TASKS  # noqa: E402

SCRATCH = Path(
    r"C:\Users\vpkar\AppData\Local\Temp\claude\D--AgenticBrowser\ed56f3af-40d7-4df9-a978-c421d8af63db\scratchpad"
)


def _fill_hidden_from_raw(task_dict: dict, raw: dict) -> dict:
    task_dict = dict(task_dict)
    task_dict["gold_patch"] = raw["fix_patch"] if "fix_patch" in raw else raw["patch"]
    task_dict["test_patch"] = raw["test_patch"]
    if "f2p_tests" in raw:
        task_dict["fail_to_pass_tests"] = list(raw["f2p_tests"].keys())
        task_dict["pass_to_pass_tests"] = list(raw["p2p_tests"].keys())
    else:
        task_dict["fail_to_pass_tests"] = json.loads(raw["FAIL_TO_PASS"])
        task_dict["pass_to_pass_tests"] = json.loads(raw["PASS_TO_PASS"])
    return task_dict


def _to_task_dict(t: dict) -> dict:
    return {
        "task_id": t["task_id"],
        "repository": t["repository"],
        "base_commit": t["base_commit"],
        "language": t["language"],
        "task_type": t["task_type"],
        "difficulty": t["difficulty"],
        "source_benchmark": t["source_benchmark"],
        "visible": {
            "task_id": t["task_id"],
            "repository": t["repository"],
            "base_commit": t["base_commit"],
            "language": t["language"],
            "problem_statement": t["problem_statement"],
            "environment_setup": t["environment_setup"],
        },
        "hidden": {
            "explicit_requirements": t["explicit_requirements"],
            "implicit_requirements": t["implicit_requirements"],
            "behavioral_constraints": t["behavioral_constraints"],
            "gold_patch": t["gold_patch"],
            "test_patch": t["test_patch"],
            "fail_to_pass_tests": t["fail_to_pass_tests"],
            "pass_to_pass_tests": t["pass_to_pass_tests"],
            "test_command": t["test_command"],
        },
    }


def build_smoke_full() -> dict:
    raw_pylint = json.loads((SCRATCH / "pylint-dev__pylint-7993.json").read_text(encoding="utf-8"))
    raw_mockito = json.loads((SCRATCH / "mockito__mockito-3167.json").read_text(encoding="utf-8"))
    raw_by_id = {"smoke-py-pylint-7993": raw_pylint, "smoke-java-mockito-3167": raw_mockito}

    full = {}
    smoke_only_flags = {}
    for t in SMOKE_TASKS:
        filled = _fill_hidden_from_raw(t, raw_by_id[t["task_id"]])
        task_dict = _to_task_dict(filled)
        Task.model_validate(task_dict)  # schema check
        full[t["task_id"]] = task_dict
        smoke_only_flags[t["task_id"]] = t["SMOKE_ONLY"]
    return full, smoke_only_flags


def main() -> None:
    SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    full, smoke_only_flags = build_smoke_full()

    payload = json.dumps(full, sort_keys=True, separators=(",", ":"))
    dataset_sha256 = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    task_manifest = {
        "schema_version": "track2-smoke-tasks-v1",
        "smoke_only": True,
        "note": "Disposable smoke tasks. SMOKE_ONLY=true on every entry -- these can never be added to Benchmark V2 after model output has been observed on them.",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(full),
        "dataset_sha256": dataset_sha256,
        "task_ids": sorted(full.keys()),
        "smoke_only_flags": smoke_only_flags,
        "tasks": full,
    }
    (SMOKE_DIR / "smoke_task_manifest.json").write_text(json.dumps(task_manifest, indent=2))
    print(f"Wrote {SMOKE_DIR / 'smoke_task_manifest.json'} ({len(full)} tasks), dataset_sha256={dataset_sha256}")

    runner = RealSandboxRunner(keep_workspace_on_error=False)
    records = []
    for task_id in sorted(full):
        task = Task.model_validate(full[task_id])
        record = qualify(task_id, task, runner)
        records.append(record)

    ready = sum(1 for r in records if r["qualification_status"] == "READY")
    env_manifest = {
        "schema_version": "track2-smoke-environment-v1",
        "smoke_only": True,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(records),
        "ready_count": ready,
        "all_ready": ready == len(records),
        "records": records,
    }
    (SMOKE_DIR / "smoke_environment_manifest.json").write_text(json.dumps(env_manifest, indent=2))
    print(f"Wrote {SMOKE_DIR / 'smoke_environment_manifest.json'}")
    print(f"\n=== SMOKE QUALIFICATION: {ready}/{len(records)} READY ===")
    for r in records:
        print(f"  {r['task_id']:30s} {r['qualification_status']}")


if __name__ == "__main__":
    main()
