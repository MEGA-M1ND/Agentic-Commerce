"""Track 2 — build and freeze the 12-task dataset.

Combines the hand-authored ground truth in `_freeze_source_data.py` with the
full gold_patch/test_patch/pass_to_pass content pulled from the two source
benchmarks (originally cached under the session scratchpad during task
selection — see SCRATCH below) into the final frozen `Task` records, split
into a visible-only file (safe for the acting-agent runner) and a full file
(evaluator-only).

Run once; already run (see tasks_visible.json / tasks_full.json /
task_manifest.json). Kept in the repo, not deleted after running, as the
permanent record of how the frozen dataset was produced — consistent with
Track 1's build-script convention (app/experiments/experiment_2d_build_*.py).
Re-running requires the raw source caches this script reads from SCRATCH;
without them, `_freeze_source_data.py` still stands alone as the readable
record of every task's hand-authored requirement breakdown.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

TASKS_DIR = Path(__file__).resolve().parent
TRACK_ROOT = TASKS_DIR.parent
sys.path.insert(0, str(TRACK_ROOT.parent.parent.parent))

from experiments.coding_agents.stage_aware_architecture.schema import Task, TaskHidden, TaskVisible  # noqa: E402
from experiments.coding_agents.stage_aware_architecture.tasks._freeze_source_data import TASKS  # noqa: E402

# One-off historical build script: originally pointed at a session-local
# scratch directory (since removed) holding raw downloaded SWE-bench/
# Multi-SWE-bench source JSON. Not re-run as part of any current pipeline —
# its frozen output (task_manifest.json etc.) is what's used going forward.
# Path replaced with a placeholder for public release.
SCRATCH = Path(os.environ.get("TRACK2_BUILD_SCRATCH_DIR", "./_scratch"))
PYTHON_FULL_PATH = SCRATCH / "bench_data" / "python_full.json"
JAVA_FULL_PATH = SCRATCH / "bench_data" / "java_full.json"

VISIBLE_PATH = TASKS_DIR / "tasks_visible.json"
FULL_PATH = TASKS_DIR / "tasks_full.json"
MANIFEST_PATH = TASKS_DIR / "task_manifest.json"


def _load_python_source() -> dict:
    return json.loads(PYTHON_FULL_PATH.read_text(encoding="utf-8"))


def _load_java_source() -> dict:
    return json.loads(JAVA_FULL_PATH.read_text(encoding="utf-8"))


def build_tasks() -> list[Task]:
    py_source = _load_python_source()
    java_source = _load_java_source()

    tasks: list[Task] = []
    for entry in TASKS:
        iid = entry["source_instance_id"]
        if entry["language"] == "python":
            raw = py_source[iid]
            gold_patch = raw["patch"]
            test_patch = raw["test_patch"]
            pass_to_pass = json.loads(raw["PASS_TO_PASS"]) if isinstance(raw["PASS_TO_PASS"], str) else raw["PASS_TO_PASS"]
        else:
            raw = java_source[iid]
            gold_patch = raw["fix_patch"] or ""
            test_patch = raw["test_patch"] or ""
            pass_to_pass = sorted((raw.get("p2p_tests") or {}).keys())

        visible = TaskVisible(
            task_id=entry["task_id"],
            repository=entry["repository"],
            base_commit=entry["base_commit"],
            language=entry["language"],
            problem_statement=entry["problem_statement"],
            environment_setup=entry["environment_setup"],
        )
        hidden = TaskHidden(
            explicit_requirements=entry["explicit_requirements"],
            implicit_requirements=entry["implicit_requirements"],
            behavioral_constraints=entry["behavioral_constraints"],
            gold_patch=gold_patch,
            test_patch=test_patch,
            fail_to_pass_tests=entry["fail_to_pass_tests"],
            pass_to_pass_tests=pass_to_pass,
            test_command=entry["test_command"],
        )
        tasks.append(
            Task(
                task_id=entry["task_id"],
                repository=entry["repository"],
                base_commit=entry["base_commit"],
                language=entry["language"],
                task_type=entry["task_type"],
                difficulty=entry["difficulty"],
                source_benchmark=entry["source_benchmark"],
                visible=visible,
                hidden=hidden,
            )
        )
    return tasks


def _dataset_sha256(tasks: list[Task]) -> str:
    payload = json.dumps(
        [t.model_dump() for t in sorted(tasks, key=lambda x: x.task_id)],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def main() -> None:
    tasks = build_tasks()
    if len(tasks) != 12:
        raise ValueError(f"expected 12 tasks, got {len(tasks)}")

    dataset_sha = _dataset_sha256(tasks)

    visible_out = {t.task_id: t.visible.model_dump() for t in tasks}
    full_out = {t.task_id: t.model_dump() for t in tasks}
    VISIBLE_PATH.write_text(json.dumps(visible_out, indent=2))
    FULL_PATH.write_text(json.dumps(full_out, indent=2))

    from collections import Counter

    difficulty_counts = Counter(t.difficulty for t in tasks)
    language_counts = Counter(t.language for t in tasks)
    type_counts = Counter(t.task_type for t in tasks)

    manifest = {
        "schema_version": "track2-tasks-v1",
        "frozen": True,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(tasks),
        "dataset_sha256": dataset_sha,
        "difficulty_counts": dict(difficulty_counts),
        "language_counts": dict(language_counts),
        "task_type_counts": dict(type_counts),
        "task_ids": sorted(t.task_id for t in tasks),
        "repository_commits": {t.task_id: {"repository": t.repository, "base_commit": t.base_commit} for t in tasks},
        "source_benchmarks": sorted({t.source_benchmark for t in tasks}),
        "provenance": (
            "6 Python tasks sourced from princeton-nlp/SWE-bench_Lite (real problem_statement, "
            "verified FAIL_TO_PASS/PASS_TO_PASS test identifiers from the benchmark's own harness). "
            "6 Java tasks sourced from ByteDance-Seed/Multi-SWE-bench_mini (real issue text from "
            "resolved_issues[].body; that dataset's OWN Python subset was found to have its issue text "
            "scrubbed to a placeholder string in this mirror and was NOT used for that reason -- Python "
            "tasks came from SWE-bench_Lite instead). Explicit/implicit/behavioral-constraint ground "
            "truth was hand-authored by reading each task's real issue text, gold patch, and hidden test "
            "patch, analogous to Track 1's held-out mission ground-truth authoring "
            "(experiments/economic_agent/2d_selective_memory/data/heldout_review.md). "
            "environment_setup/test_command strings are best-effort constructions from each project's "
            "documented build tool and the dataset's verified test identifiers -- NOT independently "
            "executed in Phase 1; the FAIL_TO_PASS/PASS_TO_PASS test identifiers are the authoritative, "
            "dataset-verified ground truth, and Phase 2 sandbox construction must verify exact "
            "invocation syntax before relying on these command strings."
        ),
        "files": {
            "tasks_visible": "tasks/tasks_visible.json",
            "tasks_full": "tasks/tasks_full.json (evaluator-only; never read by acting-agent prompt construction)",
        },
        "immutability_note": (
            "After this freeze, task wording and ground truth may not change based on any experimental "
            "result. A genuine error discovered later must be documented and versioned, never silently "
            "edited in place."
        ),
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2))

    print(f"Wrote {len(tasks)} tasks to {VISIBLE_PATH} and {FULL_PATH}")
    print(f"Dataset sha256: {dataset_sha}")
    print(f"Difficulty: {dict(difficulty_counts)}  Language: {dict(language_counts)}  Type: {dict(type_counts)}")
    print(f"Manifest written to {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
