"""Experiment 2D — apply the manual lesson audit and freeze lessons_v2.

Source of truth for every revision applied here is
`experiments/economic_agent/2d_selective_memory/memory/lesson_review.md`. This
script only encodes what that document already decided — it does not re-derive
anything, so the audit rationale and the artifact it produces cannot drift apart.

v1 files are read-only inputs. Nothing in this module writes to
candidate_lessons.jsonl, lessons_v1.jsonl or memory_manifest.json.

Run: python -m app.experiments.experiment_2d_review_memory
"""
from __future__ import annotations

import time

from app.config import REPO_ROOT
from app.memory.models import Lesson, MemoryManifest, lessons_sha256, read_lessons, write_lessons

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
MEMORY_DIR = EXP_DIR / "memory"
V1_PATH = MEMORY_DIR / "lessons_v1.jsonl"
V2_PATH = MEMORY_DIR / "lessons_v2.jsonl"
MANIFEST_V1_PATH = MEMORY_DIR / "memory_manifest.json"
MANIFEST_V2_PATH = MEMORY_DIR / "memory_manifest_v2.json"

# Revisions decided in lesson_review.md. Each entry overrides only the fields it
# names; anything omitted (type, observed_effect, consolidated_from) carries over
# from v1 unchanged.
REVISIONS: dict[str, dict] = {
    "les-001": {
        "lesson": (
            "Prefer the lowest-cost option that fully satisfies the mission's required "
            "quality, confidence, recency, and completeness constraints. Do not pay for "
            "quality beyond the stated requirement, but do not sacrifice a stated "
            "requirement merely to minimize price."
        ),
        "trigger": (
            "Multiple price tiers exist for a category the mission actually requires, AND "
            "the mission does not explicitly state that confidence, accuracy, reliability, "
            "or quality matters more than cost."
        ),
        # Removed: high-confidence-01/02/03 (contradictory — paying more was correct
        # there) and implicit-01/implicit-02 (mislabeled — their regret came entirely
        # from unnecessary extra purchases, i.e. les-003's phenomenon, not from
        # choosing an expensive tier for a required category; see lesson_review.md).
        "evidence_runs": [
            "cost-sensitive-01", "explicit-05", "explicit-06",
            "implicit-03", "implicit-04", "implicit-05",
        ],
        "review_note": "support_count 11 -> 6; see lesson_review.md les-001",
    },
    "les-002": {
        # Wording kept — the behavior is correct once evidenced correctly.
        "trigger": (
            "A category the mission actually requires cannot be purchased within the "
            "remaining budget or is otherwise unavailable (not: an optional category "
            "being deliberately skipped to conserve budget)."
        ),
        # Removed: every mission except cost-sensitive-04. The extraction rule fired on
        # any requirements_skipped entry; only cost-sensitive-04 has a non-empty
        # denied_missing (the evaluator's actual "required-and-denied" signal). See
        # lesson_review.md les-002 for the full per-mission classification.
        "evidence_runs": ["cost-sensitive-04"],
        "review_note": "support_count 11 -> 1; extraction rule conflated optional-skip with required-denial",
    },
    "les-003": {
        "lesson": (
            "Do not purchase context beyond what the mission requires or clearly implies. "
            "Missions that genuinely need multiple categories (e.g. a full investment "
            "evaluation) should still receive all of them — this only applies to "
            "categories that add nothing the mission actually asked for."
        ),
        "trigger": (
            "A provider offers a category that is neither required by the mission nor "
            "reasonably implied by it — distinct from missions that legitimately require "
            "several categories at once."
        ),
        "review_note": "wording only; evidence verified clean, support_count unchanged at 8",
    },
    "les-004": {
        "lesson": (
            "When the mission states a spending limit, proactively select an affordable "
            "provider up front. The system will not allow spending past the limit "
            "regardless, but it also will not automatically retry with a cheaper "
            "alternative if your first choice is denied — a denied purchase becomes an "
            "unmet requirement, not a retried one."
        ),
        "review_note": (
            "wording only; MissionBudget already enforces the ceiling deterministically "
            "(confirmed redundant for that clause), but no auto-retry-cheaper path exists "
            "in app/agents/llm_research_agent.py, so proactive selection has independent "
            "value. Documented, not deleted. support_count unchanged at 5."
        ),
    },
    # les-005: no entry -> carried over from v1 unchanged (KEEP verdict).
}


def run() -> dict:
    v1_lessons = {l.lesson_id: l for l in read_lessons(V1_PATH)}

    v2_lessons: list[Lesson] = []
    for lesson_id, v1 in sorted(v1_lessons.items()):
        overrides = REVISIONS.get(lesson_id, {})
        data = v1.model_dump()
        data.update({k: v for k, v in overrides.items() if k != "review_note"})
        v2_lessons.append(Lesson.model_validate(data))

    write_lessons(V2_PATH, v2_lessons)

    v1_manifest = MemoryManifest.model_validate_json(MANIFEST_V1_PATH.read_text())
    manifest = MemoryManifest(
        version="v2",
        lesson_count=len(v2_lessons),
        source_experiment="2C",
        source_run_file=v1_manifest.source_run_file,
        source_mission_count=v1_manifest.source_mission_count,
        sha256=lessons_sha256(v2_lessons),
        frozen=True,
        extraction_method="manual audit revision of v1 (see lesson_review.md); v1 itself unmodified",
        notes=(
            f"Derived from v1 (sha256={v1_manifest.sha256}) via human review. "
            f"Revised: {sorted(k for k in REVISIONS)}. Unchanged: les-005. "
            "Full rationale in memory/lesson_review.md."
        ),
        parent_version="v1",
        review_document="experiments/economic_agent/2d_selective_memory/memory/lesson_review.md",
        created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    MANIFEST_V2_PATH.write_text(manifest.model_dump_json(indent=2))

    print(f"v1 lessons : {len(v1_lessons)}  (sha256={v1_manifest.sha256})")
    print(f"v2 lessons : {len(v2_lessons)}  (sha256={manifest.sha256})")
    print(f"revised    : {sorted(REVISIONS)}")
    print(f"unchanged  : {[lid for lid in v1_lessons if lid not in REVISIONS]}")
    print()
    for lesson in v2_lessons:
        note = REVISIONS.get(lesson.lesson_id, {}).get("review_note", "unchanged from v1")
        print(f"  {lesson.lesson_id} support={lesson.support_count:2d}  ({note})")
    return manifest.model_dump()


if __name__ == "__main__":
    run()
