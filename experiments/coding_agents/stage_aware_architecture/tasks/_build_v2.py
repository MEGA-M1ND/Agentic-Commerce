"""Track 2 Phase 2C, Task 5 -- build Benchmark V2.

V2 = the 10 V1 tasks that reached READY (byte-identical, read straight from
the frozen tasks_full.json -- never re-authored) PLUS 2 new Java
replacements for java-jackson-databind-3666 (ENVIRONMENT_FAILURE) and
java-jib-4144 (INVALID_GOLD_ROUNDTRIP). Writes VERSIONED files; V1's
tasks_full.json/tasks_visible.json/task_manifest.json/
hidden_requirement_audit.json/.md are never modified or overwritten -- see
tasks/v1_status.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from experiments.coding_agents.stage_aware_architecture.schema import Task
from experiments.coding_agents.stage_aware_architecture.tasks._v2_replacement_task_data import REPLACEMENT_TASKS

TASKS_DIR = Path(__file__).resolve().parent

REMOVED_TASK_IDS = {"java-jackson-databind-3666", "java-jib-4144"}


def _replacement_to_task_dict(r: dict) -> dict:
    return {
        "task_id": r["task_id"],
        "repository": r["repository"],
        "base_commit": r["base_commit"],
        "language": r["language"],
        "task_type": r["task_type"],
        "difficulty": r["difficulty"],
        "source_benchmark": r["source_benchmark"],
        "visible": {
            "task_id": r["task_id"],
            "repository": r["repository"],
            "base_commit": r["base_commit"],
            "language": r["language"],
            "problem_statement": r["problem_statement"],
            "environment_setup": r["environment_setup"],
        },
        "hidden": {
            "explicit_requirements": r["explicit_requirements"],
            "implicit_requirements": r["implicit_requirements"],
            "behavioral_constraints": r["behavioral_constraints"],
            "gold_patch": "",  # filled in below from the cached raw dataset record
            "test_patch": "",
            "fail_to_pass_tests": [],
            "pass_to_pass_tests": [],
            "test_command": r["test_command"],
        },
    }


def build_tasks_v2(raw_dubbo: dict, raw_logstash: dict) -> dict:
    full_v1 = json.loads((TASKS_DIR / "tasks_full.json").read_text())
    retained = {tid: t for tid, t in full_v1.items() if tid not in REMOVED_TASK_IDS}
    assert len(retained) == 10, f"expected 10 retained tasks, got {len(retained)}"

    raw_by_id = {"java-dubbo-11781": raw_dubbo, "java-logstash-14058": raw_logstash}
    replacements = {}
    for r in REPLACEMENT_TASKS:
        d = _replacement_to_task_dict(r)
        raw = raw_by_id[r["task_id"]]
        d["hidden"]["gold_patch"] = raw["fix_patch"]
        d["hidden"]["test_patch"] = raw["test_patch"]
        d["hidden"]["fail_to_pass_tests"] = list(raw["f2p_tests"].keys())
        d["hidden"]["pass_to_pass_tests"] = list(raw["p2p_tests"].keys())
        # Validate against schema.py before freezing.
        Task.model_validate(d)
        replacements[r["task_id"]] = d

    full_v2 = {**retained, **replacements}
    assert len(full_v2) == 12
    return full_v2


def build_visible_v2(full_v2: dict) -> dict:
    return {tid: t["visible"] for tid, t in full_v2.items()}


def build_manifest_v2(full_v2: dict) -> dict:
    task_ids = sorted(full_v2.keys())
    difficulty_counts = {"low": 0, "medium": 0, "high": 0}
    language_counts = {"python": 0, "java": 0}
    task_type_counts = {"bug_fix": 0, "feature": 0}
    repository_commits = {}
    for tid in task_ids:
        t = full_v2[tid]
        difficulty_counts[t["difficulty"]] += 1
        language_counts[t["language"]] += 1
        task_type_counts[t["task_type"]] += 1
        repository_commits[tid] = {"repository": t["repository"], "base_commit": t["base_commit"]}

    payload = json.dumps(full_v2, sort_keys=True, separators=(",", ":"))
    dataset_sha256 = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    return {
        "schema_version": "track2-tasks-v2",
        "frozen": True,
        "benchmark_version": "V2",
        "supersedes": "V1 (tasks/task_manifest.json, dataset_sha256 afa319f551f8577d02193964bfab905c7cf65c3c8c38c12c7d03d72019884c25) -- V1 preserved unmodified, see tasks/v1_status.json",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_count": len(task_ids),
        "dataset_sha256": dataset_sha256,
        "difficulty_counts": difficulty_counts,
        "language_counts": language_counts,
        "task_type_counts": task_type_counts,
        "task_ids": task_ids,
        "repository_commits": repository_commits,
        "replaced_tasks": {
            "removed": sorted(REMOVED_TASK_IDS),
            "added": sorted(r["task_id"] for r in REPLACEMENT_TASKS),
            "removal_reason": {
                "java-jackson-databind-3666": "ENVIRONMENT_FAILURE -- historical parent dependency com.fasterxml.jackson:jackson-base:2.14.1-SNAPSHOT is no longer resolvable (see docs/environment-qualification.md)",
                "java-jib-4144": "INVALID_GOLD_ROUNDTRIP -- frozen test scope (jib-cli:test) contains pre-existing failures unrelated to the gold patch (see docs/environment-qualification.md)",
            },
        },
        "source_benchmarks": ["Multi-SWE-bench_mini", "SWE-bench_Lite"],
        "provenance": (
            "10 tasks retained byte-identical from Benchmark V1 (tasks/tasks_full.json), "
            "unchanged. 2 new Java tasks (java-dubbo-11781, java-logstash-14058) added from "
            "ByteDance-Seed/Multi-SWE-bench_mini, selected using ONLY dataset metadata, repository "
            "build/CI metadata, and gold-round-trip environment qualification (zero model/coding-agent "
            "calls) -- see tasks/v2_candidate_screening.md for the full candidate list and selection "
            "rationale."
        ),
        "files": {
            "tasks_visible": "tasks/tasks_visible_v2.json",
            "tasks_full": "tasks/tasks_v2.json (evaluator-only; never read by acting-agent prompt construction)",
        },
        "immutability_note": "After this freeze, task wording and ground truth may not change based on any experimental result. A genuine error discovered later must be documented and versioned (V3), never silently edited in place.",
    }


def main() -> None:
    # One-off historical build script: originally pointed at a session-local
    # scratch directory (since removed) holding raw downloaded SWE-bench/
    # Multi-SWE-bench source JSON. Not re-run as part of any current
    # pipeline — its frozen output (tasks_v2.json etc.) is what's used going
    # forward. Path replaced with a placeholder for public release.
    scratch = Path(os.environ.get("TRACK2_BUILD_SCRATCH_DIR", "./_scratch"))
    raw_dubbo = json.loads((scratch / "apache__dubbo-11781.json").read_text(encoding="utf-8"))
    raw_logstash = json.loads((scratch / "elastic__logstash-14058.json").read_text(encoding="utf-8"))

    full_v2 = build_tasks_v2(raw_dubbo, raw_logstash)
    visible_v2 = build_visible_v2(full_v2)
    manifest_v2 = build_manifest_v2(full_v2)

    (TASKS_DIR / "tasks_v2.json").write_text(json.dumps(full_v2, indent=2))
    (TASKS_DIR / "tasks_visible_v2.json").write_text(json.dumps(visible_v2, indent=2))
    (TASKS_DIR / "task_manifest_v2.json").write_text(json.dumps(manifest_v2, indent=2))

    print(f"Wrote tasks_v2.json ({len(full_v2)} tasks)")
    print(f"Wrote tasks_visible_v2.json")
    print(f"Wrote task_manifest_v2.json, dataset_sha256={manifest_v2['dataset_sha256']}")
    print(f"difficulty_counts: {manifest_v2['difficulty_counts']}")
    print(f"language_counts: {manifest_v2['language_counts']}")
    print(f"task_type_counts: {manifest_v2['task_type_counts']}")


if __name__ == "__main__":
    main()
