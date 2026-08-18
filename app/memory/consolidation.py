"""Experiment 2D — lesson consolidation.

Raw extraction can emit semantically duplicated lessons. Consolidation groups
near-duplicates into one canonical lesson while PRESERVING every evidence mission
and recomputing support from the union of unique missions.

Raw candidates are never overwritten: `candidate_lessons.jsonl` and
`lessons_v1.jsonl` both persist, so the consolidation step is auditable.
"""
from __future__ import annotations

from app.memory.models import Lesson
from app.memory.retrieval import tokenize

# Two lessons are near-duplicates when their text token sets overlap this much.
# Deliberately high: over-merging would inflate support counts by fusing distinct
# claims, which is a worse failure than leaving two similar lessons separate.
DUPLICATE_THRESHOLD = 0.6


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def consolidate(candidates: list[Lesson]) -> list[Lesson]:
    """Group near-duplicate candidates into canonical lessons.

    Grouping only ever occurs within the same lesson `type` — merging a `safety`
    lesson into an `optimization` lesson would silently change its meaning.
    """
    remaining = sorted(candidates, key=lambda l: (-l.support_count, l.lesson_id))
    groups: list[list[Lesson]] = []

    for lesson in remaining:
        placed = False
        for group in groups:
            head = group[0]
            if head.type != lesson.type:
                continue
            if _jaccard(tokenize(head.lesson), tokenize(lesson.lesson)) >= DUPLICATE_THRESHOLD:
                group.append(lesson)
                placed = True
                break
        if not placed:
            groups.append([lesson])

    consolidated: list[Lesson] = []
    for index, group in enumerate(groups, start=1):
        # The best-supported member becomes canonical; evidence is the UNION across
        # the group so no supporting mission is lost in the merge.
        canonical = max(group, key=lambda l: (l.support_count, l.lesson_id))
        evidence: set[str] = set()
        for member in group:
            evidence.update(member.evidence_runs)
        consolidated.append(
            Lesson(
                lesson_id=f"les-{index:03d}",
                lesson=canonical.lesson,
                type=canonical.type,
                trigger=canonical.trigger,
                evidence_runs=sorted(evidence),
                observed_effect=canonical.observed_effect,
                status="active",
                consolidated_from=sorted(m.lesson_id for m in group),
            )
        )
    return sorted(consolidated, key=lambda l: l.lesson_id)
