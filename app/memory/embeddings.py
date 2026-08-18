"""Experiment 2D — frozen local sentence-embedding backend for TRUE semantic
retrieval (Arms C/D/E), replacing the earlier lexical TF-IDF approximation
(`app/memory/retrieval.py`'s `LexicalTfIdfRetriever`, retained only as a
debugging fallback — see that module's docstring).

"Deterministic" here means "a fixed, reproducible model that always encodes
the same text to the same vector," not "no model at all." The model is
loaded once, pinned to a specific revision (not a moving branch), and run in
eval mode on CPU with no dropout or sampling — encoding is a pure function of
its input text.

CRITICAL boundary, enforced by construction, not convention: a lesson's
embedding is built from `lesson.lesson + " " + lesson.trigger` and NOTHING
else. It never sees `evidence_runs` (mission ids), `observed_effect` (which
contains outcome-derived numbers, e.g. "$0.06 more than the cheapest
sufficient basket" — literally observed evaluator output), or
`support_count`. Support-based reranking happens strictly after semantic
similarity is computed, in `retrieval.py`'s `arm_d`/`arm_e` — never inside
the embedding itself. See `lesson_embedding_text()`, the single choke point
for what text ever reaches the model.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Callable, Optional

from app.memory.models import Lesson

# Pinned to a specific commit, not "main" — a moving branch would silently
# break reproducibility of the frozen embedding artifact's sha256 months from
# now if the upstream repo ever re-uploads weights under the same tag.
EMBEDDING_MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
# Resolved from HF hub's "main" ref at setup time (2026-08-14) and hard-pinned here —
# see the local cache snapshot dir name after first download for how this was found.
EMBEDDING_MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
EMBEDDING_DIM = 384
NORMALIZED = True
SIMILARITY_METRIC = "cosine"

_model = None


def _load_model():
    """Loads from the local HF cache only, once the pinned revision has been
    downloaded — no network call on every retrieval, which is the whole point
    of a LOCAL model (no per-run API variability or cost)."""
    global _model
    if _model is None:
        import os

        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(
            EMBEDDING_MODEL_ID, revision=EMBEDDING_MODEL_REVISION, local_files_only=True
        )
        _model.eval()
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Real inference path: eval-mode encoder, no dropout, CPU float32,
    L2-normalized output (so cosine similarity reduces to a dot product).
    Deterministic — the only source of run-to-run inference variability
    (GPU nondeterminism) does not apply on CPU float32 for this model."""
    model = _load_model()
    vectors = model.encode(list(texts), normalize_embeddings=NORMALIZED, convert_to_numpy=True)
    return [v.tolist() for v in vectors]


def lesson_embedding_text(lesson: Lesson) -> str:
    """The ONLY text ever embedded for a lesson. Deliberately excludes
    evidence_runs, observed_effect, and support_count — see module docstring."""
    return f"{lesson.lesson} {lesson.trigger}"


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return round(dot / (norm_a * norm_b), 6)


def build_lesson_embeddings(lessons: list[Lesson]) -> dict[str, list[float]]:
    """Build the frozen embedding set for a lesson corpus, in lesson_id order
    for reproducible batching. This is the ONLY function that should ever be
    called against real lesson content to produce the immutable artifact —
    retrieval at query time loads the artifact rather than recomputing it."""
    ordered = sorted(lessons, key=lambda l: l.lesson_id)
    texts = [lesson_embedding_text(l) for l in ordered]
    vectors = embed_texts(texts)
    return {l.lesson_id: v for l, v in zip(ordered, vectors)}


def embeddings_sha256(embeddings_by_id: dict[str, list[float]]) -> str:
    payload = json.dumps(
        {lid: embeddings_by_id[lid] for lid in sorted(embeddings_by_id)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_lesson_embeddings(path, embeddings_by_id: dict[str, list[float]]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for lesson_id in sorted(embeddings_by_id):
            f.write(json.dumps({"lesson_id": lesson_id, "embedding": embeddings_by_id[lesson_id]}) + "\n")


def read_lesson_embeddings(path) -> dict[str, list[float]]:
    embeddings: dict[str, list[float]] = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rec = json.loads(line)
                embeddings[rec["lesson_id"]] = rec["embedding"]
    return embeddings


class SemanticRetriever:
    """Primary Experiment 2D retriever (Arms C/D/E). Lesson-side vectors come
    from the frozen precomputed artifact (never recomputed at retrieval
    time); the mission-side query is embedded live with the same pinned
    model, via an injected `embed_fn` so tests can supply fixed synthetic
    vectors without loading the real model (see `tests/test_experiment_2d.py`,
    `StubEmbeddingFn`). Per-instance query cache avoids re-embedding the same
    mission text once per lesson (arms call `.similarity()` once per
    candidate lesson)."""

    def __init__(
        self,
        lessons: list[Lesson],
        lesson_embeddings: dict[str, list[float]],
        embed_fn: Optional[Callable[[str], list[float]]] = None,
    ):
        self.lessons = lessons
        self._embeddings = lesson_embeddings
        self._embed_fn = embed_fn or (lambda text: embed_texts([text])[0])
        self._query_cache: dict[str, list[float]] = {}

    def _embed_query(self, query: str) -> list[float]:
        if query not in self._query_cache:
            self._query_cache[query] = self._embed_fn(query)
        return self._query_cache[query]

    def similarity(self, query: str, lesson: Lesson) -> float:
        """Query text is used exactly as given — live mission text only. This
        function never reads evaluator ground truth, and the mission text is
        the sole determinant of the resulting vector."""
        if lesson.lesson_id not in self._embeddings:
            return 0.0
        q_vec = self._embed_query(query)
        return cosine(q_vec, self._embeddings[lesson.lesson_id])


def embedding_manifest(
    *,
    lessons_source_version: str,
    lessons_source_sha256: str,
    artifact_file: str,
    artifact_sha256: str,
    created_at: str,
) -> dict:
    return {
        "embedding_model": EMBEDDING_MODEL_ID,
        "embedding_model_revision": EMBEDDING_MODEL_REVISION,
        "embedding_dim": EMBEDDING_DIM,
        "normalized": NORMALIZED,
        "similarity_metric": SIMILARITY_METRIC,
        "source_text_fields": ["lesson", "trigger"],
        "excluded_fields": ["evidence_runs", "observed_effect", "support_count"],
        "lessons_source_version": lessons_source_version,
        "lessons_source_sha256": lessons_source_sha256,
        "artifact_file": artifact_file,
        "artifact_sha256": artifact_sha256,
        "frozen": True,
        "created_at": created_at,
    }
