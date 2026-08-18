"""Experiment 2D — selective trajectory memory: data model.

Lessons are ATOMIC and provenance-backed. A lesson is never a prose summary of a
run; it is one transferable claim plus the specific historical missions that
support it, so `support_count` can always be audited back to evidence.
"""
from __future__ import annotations

import hashlib
import json
from typing import Literal, Optional

from pydantic import BaseModel, Field

LessonType = Literal["strategy", "recovery", "optimization", "safety"]


class Lesson(BaseModel):
    lesson_id: str
    lesson: str
    type: LessonType
    trigger: str
    # Unique historical mission ids providing evidence. This list — not the number
    # of times an extractor emitted the lesson — defines support_count.
    evidence_runs: list[str] = Field(default_factory=list)
    observed_effect: str = ""
    status: Literal["active", "retired"] = "active"
    # Set only by consolidation, never by extraction.
    consolidated_from: list[str] = Field(default_factory=list)

    @property
    def support_count(self) -> int:
        """Number of UNIQUE historical missions supporting this lesson. Deriving it
        from the evidence set makes double-counting structurally impossible: an
        extractor that emits the same lesson three times for one mission still
        yields support_count == 1."""
        return len(set(self.evidence_runs))

    def to_record(self) -> dict:
        d = self.model_dump()
        d["support_count"] = self.support_count
        return d


class MemoryManifest(BaseModel):
    version: str
    lesson_count: int
    source_experiment: str
    source_run_file: str
    source_mission_count: int
    sha256: str
    frozen: bool = True
    extraction_method: str = ""
    notes: str = ""
    # Optional, additive — populated for v2+ so a revised manifest can be traced back
    # to what it was reviewed against without touching the parent's own files.
    parent_version: Optional[str] = None
    review_document: Optional[str] = None
    created_at: Optional[str] = None


class RetrievedLesson(BaseModel):
    lesson_id: str
    lesson: str
    semantic_relevance: float
    support_count: int
    normalized_support: float
    rerank_score: float


def lessons_sha256(lessons: list[Lesson]) -> str:
    """Deterministic hash over the canonical lesson set. Sorted by lesson_id and
    serialized with sorted keys so the same logical memory always hashes identically
    regardless of construction order."""
    payload = json.dumps(
        [l.to_record() for l in sorted(lessons, key=lambda x: x.lesson_id)],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_lessons(path, lessons: list[Lesson]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for lesson in sorted(lessons, key=lambda x: x.lesson_id):
            f.write(json.dumps(lesson.to_record()) + "\n")


def read_lessons(path) -> list[Lesson]:
    lessons: list[Lesson] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                lessons.append(Lesson.model_validate_json(line))
    return lessons
