"""Experiment 2D — build the frozen semantic-embedding artifact for lessons_v2.

Run once, against the already-frozen lessons_v2.jsonl (sha256
a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9). Does NOT
modify lessons_v2 itself — this only adds a parallel, equally-immutable
artifact (per-lesson embedding vectors) built exclusively from each lesson's
`lesson` + `trigger` text (see app/memory/embeddings.py's module docstring for
why evidence_runs/observed_effect/support_count are excluded).
"""
from __future__ import annotations

import time

from app.config import REPO_ROOT
from app.memory import embeddings
from app.memory.models import lessons_sha256, read_lessons

MEMORY_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory" / "memory"
LESSONS_V2_PATH = MEMORY_DIR / "lessons_v2.jsonl"
ARTIFACT_PATH = MEMORY_DIR / "lesson_embeddings_v2.jsonl"
MANIFEST_PATH = MEMORY_DIR / "embedding_manifest.json"

EXPECTED_V2_SHA256 = "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"


def main() -> None:
    lessons = read_lessons(LESSONS_V2_PATH)
    actual_sha = lessons_sha256(lessons)
    if actual_sha != EXPECTED_V2_SHA256:
        raise RuntimeError(
            f"lessons_v2.jsonl sha256 mismatch: expected {EXPECTED_V2_SHA256}, got {actual_sha}. "
            "Refusing to build embeddings against an unexpectedly-changed frozen file."
        )

    lesson_embeddings = embeddings.build_lesson_embeddings(lessons)
    embeddings.write_lesson_embeddings(ARTIFACT_PATH, lesson_embeddings)
    artifact_sha = embeddings.embeddings_sha256(lesson_embeddings)

    manifest = embeddings.embedding_manifest(
        lessons_source_version="v2",
        lessons_source_sha256=actual_sha,
        artifact_file=ARTIFACT_PATH.name,
        artifact_sha256=artifact_sha,
        created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    MANIFEST_PATH.write_text(__import__("json").dumps(manifest, indent=2))

    print(f"Wrote {len(lesson_embeddings)} lesson embeddings to {ARTIFACT_PATH}")
    print(f"Artifact sha256: {artifact_sha}")
    print(f"Manifest written to {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
