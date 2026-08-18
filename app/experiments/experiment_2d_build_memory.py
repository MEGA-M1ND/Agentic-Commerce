"""Experiment 2D Phase 1 — build and freeze the lesson memory.

Pipeline:  frozen 2C trajectories → candidate lessons → consolidation → frozen v1

Both stages persist: `candidate_lessons.jsonl` is never overwritten by
consolidation, so the merge remains auditable.

Entry points for Experiment 2D live here rather than under
`experiments/economic_agent/2d_selective_memory/scripts/` because that directory
name is not a valid Python identifier (leading digit), so `-m` cannot address it,
and executing by path puts that directory on sys.path[0] which breaks stdlib
resolution in this environment. The experiment directory therefore holds config,
data, memory artifacts and results; runnable code lives in app/experiments/ with
every other runner in this repo. Documented in the experiment README.

Run: python -m app.experiments.experiment_2d_build_memory
"""
from __future__ import annotations

import json

from app.config import REPO_ROOT
from app.memory.consolidation import consolidate
from app.memory.extraction import extract_candidate_lessons
from app.memory.models import MemoryManifest, lessons_sha256, write_lessons

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
MEMORY_DIR = EXP_DIR / "memory"
SOURCE_RUN = (
    REPO_ROOT / "data" / "experiment_results"
    / "experiment_02c_mission_detail-20260813T044103Z.json"
)


def run() -> dict:
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)

    # Phase 1 deliberately does not generate the held-out set, so this is empty here.
    # Once split_manifest.json exists, its ids are passed to the extractor and the
    # leakage guard raises if any appear in the source trajectories.
    heldout_path = EXP_DIR / "data" / "split_manifest.json"
    heldout_ids: set[str] = set()
    if heldout_path.exists():
        heldout_ids = set(json.loads(heldout_path.read_text()).get("heldout_missions", []))

    candidates = extract_candidate_lessons(SOURCE_RUN, heldout_mission_ids=heldout_ids)
    write_lessons(MEMORY_DIR / "candidate_lessons.jsonl", candidates)

    lessons = consolidate(candidates)
    write_lessons(MEMORY_DIR / "lessons_v1.jsonl", lessons)

    source_missions = len(json.loads(SOURCE_RUN.read_text()))
    manifest = MemoryManifest(
        version="v1",
        lesson_count=len(lessons),
        source_experiment="2C",
        source_run_file=SOURCE_RUN.name,
        source_mission_count=source_missions,
        sha256=lessons_sha256(lessons),
        frozen=True,
        extraction_method="deterministic rule-based over frozen 2C evaluations (no LLM)",
        notes=(
            "Extracted only from the CLEAN 2C run. The earlier run (…035037Z) is excluded "
            "as contaminated by the planning_failed conflation bug."
        ),
    )
    (MEMORY_DIR / "memory_manifest.json").write_text(manifest.model_dump_json(indent=2))

    print(f"source run   : {SOURCE_RUN.name} ({source_missions} missions)")
    print(f"candidates   : {len(candidates)}")
    print(f"consolidated : {len(lessons)}")
    print(f"sha256       : {manifest.sha256}")
    print(f"heldout ids visible to extraction: {len(heldout_ids)} (must be 0 in Phase 1)")
    print()
    for lesson in lessons:
        print(f"  {lesson.lesson_id} [{lesson.type:12s}] support={lesson.support_count:2d}  {lesson.lesson[:76]}")
    return manifest.model_dump()


if __name__ == "__main__":
    run()
