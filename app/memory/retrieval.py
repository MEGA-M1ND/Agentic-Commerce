"""Experiment 2D — retrieval arms A/B/C/D/E.

The arms below are retriever-agnostic: each takes any object implementing
`Retriever` (a `similarity(query, lesson) -> float` method) and never cares how
that score was computed. This is what makes swapping the retrieval backend a
one-line change at the call site rather than a rewrite of the arms.

The PRIMARY Experiment 2D retriever is `SemanticRetriever`
(`app/memory/embeddings.py`) — true semantic retrieval via a frozen local
sentence-embedding model. `LexicalTfIdfRetriever` below is a LEXICAL retriever
(deterministic TF-IDF cosine over lesson text+trigger vs mission text, pure
Python, no embedding model) kept only as a debugging/comparison fallback — it
is explicitly NOT what C_SEMANTIC_TOP3/D/E use for the actual experiment. Its
trade-offs relative to the semantic retriever:

  + fully reproducible with zero dependencies beyond the stdlib,
  + zero inference cost,
  - lexical only: cannot match paraphrases that share no vocabulary, which is
    exactly the gap true semantic retrieval was introduced to close.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Protocol

from app.memory.models import Lesson, RetrievedLesson


class Retriever(Protocol):
    """Structural interface every arm below depends on. Both
    `SemanticRetriever` (embeddings.py, primary) and `LexicalTfIdfRetriever`
    (below, debugging fallback) satisfy it."""

    def similarity(self, query: str, lesson: Lesson) -> float: ...


_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "for", "in", "on", "is", "are", "it",
    "that", "this", "with", "as", "be", "by", "not", "do", "does", "when", "only",
    "its", "if", "at", "from", "than", "they", "them", "you", "your", "i", "me", "my",
}


def tokenize(text: str) -> set[str]:
    return {
        t for t in re.split(r"[^a-z0-9]+", (text or "").lower())
        if t and len(t) > 2 and t not in _STOPWORDS
    }


class LexicalTfIdfRetriever:
    """Deterministic lexical retriever. IDF is computed over the lesson corpus only,
    so retrieval scores never depend on the mission set — a mission cannot shift the
    ranking of lessons for other missions."""

    def __init__(self, lessons: list[Lesson]):
        self.lessons = lessons
        self._docs = {l.lesson_id: tokenize(f"{l.lesson} {l.trigger}") for l in lessons}
        n = max(len(lessons), 1)
        df: Counter = Counter()
        for tokens in self._docs.values():
            df.update(tokens)
        # Smoothed IDF; +1 keeps weights positive for terms appearing in every doc.
        self._idf = {term: math.log((n + 1) / (count + 1)) + 1.0 for term, count in df.items()}

    def similarity(self, query: str, lesson: Lesson) -> float:
        q_tokens = tokenize(query)
        d_tokens = self._docs.get(lesson.lesson_id, set())
        if not q_tokens or not d_tokens:
            return 0.0
        shared = q_tokens & d_tokens
        if not shared:
            return 0.0
        numerator = sum(self._idf.get(t, 1.0) ** 2 for t in shared)
        q_norm = math.sqrt(sum(self._idf.get(t, 1.0) ** 2 for t in q_tokens))
        d_norm = math.sqrt(sum(self._idf.get(t, 1.0) ** 2 for t in d_tokens))
        if q_norm == 0 or d_norm == 0:
            return 0.0
        return round(numerator / (q_norm * d_norm), 6)


def _max_support(lessons: list[Lesson]) -> int:
    return max((l.support_count for l in lessons), default=1) or 1


def _score(lesson: Lesson, relevance: float, max_support: int, use_support: bool) -> RetrievedLesson:
    normalized_support = lesson.support_count / max_support if max_support else 0.0
    rerank = relevance * normalized_support if use_support else relevance
    return RetrievedLesson(
        lesson_id=lesson.lesson_id,
        lesson=lesson.lesson,
        semantic_relevance=round(relevance, 6),
        support_count=lesson.support_count,
        normalized_support=round(normalized_support, 6),
        rerank_score=round(rerank, 6),
    )


# --------------------------------------------------------------------- the arms
def arm_a_static(*_args, **_kwargs) -> list[RetrievedLesson]:
    """No memory at all. Must reproduce the frozen Experiment 2C path exactly."""
    return []


def arm_b_full_memory(lessons: list[Lesson], _mission_text: str, **_) -> list[RetrievedLesson]:
    """Every active lesson, unranked and unfiltered — tests whether simply supplying
    all known-correct lessons helps or costs tokens and attention."""
    active = [l for l in lessons if l.status == "active"]
    max_support = _max_support(active)
    return [_score(l, 1.0, max_support, use_support=False) for l in active]


def arm_c_semantic_top3(
    lessons: list[Lesson], mission_text: str, retriever: Retriever, top_k: int = 3, **_
) -> list[RetrievedLesson]:
    """Top-k by semantic relevance to the mission text only. Deliberately does not
    consider outcomes — using outcome information here would leak evaluation signal
    into retrieval."""
    active = [l for l in lessons if l.status == "active"]
    max_support = _max_support(active)
    scored = [_score(l, retriever.similarity(mission_text, l), max_support, use_support=False)
              for l in active]
    scored = [s for s in scored if s.semantic_relevance > 0]
    scored.sort(key=lambda s: (-s.rerank_score, s.lesson_id))
    return scored[:top_k]


def arm_d_relevance_x_support(
    lessons: list[Lesson], mission_text: str, retriever: Retriever, top_k: int = 3, **_
) -> list[RetrievedLesson]:
    """rerank = semantic_relevance × normalized_support."""
    active = [l for l in lessons if l.status == "active"]
    max_support = _max_support(active)
    scored = [_score(l, retriever.similarity(mission_text, l), max_support, use_support=True)
              for l in active]
    scored = [s for s in scored if s.semantic_relevance > 0]
    scored.sort(key=lambda s: (-s.rerank_score, s.lesson_id))
    return scored[:top_k]


def arm_e_threshold_gated(
    lessons: list[Lesson], mission_text: str, retriever: Retriever,
    threshold: float = 0.0, top_k: int = 3, **_
) -> list[RetrievedLesson]:
    """Drop lessons below a frozen relevance threshold, THEN rank by
    relevance × normalized support. Returning zero lessons is a valid outcome —
    the system must not be forced to retrieve when nothing is relevant enough."""
    active = [l for l in lessons if l.status == "active"]
    max_support = _max_support(active)
    scored = []
    for lesson in active:
        relevance = retriever.similarity(mission_text, lesson)
        if relevance < threshold:
            continue
        scored.append(_score(lesson, relevance, max_support, use_support=True))
    scored.sort(key=lambda s: (-s.rerank_score, s.lesson_id))
    return scored[:top_k]


ARMS = {
    "A_STATIC_2C": arm_a_static,
    "B_FULL_MEMORY": arm_b_full_memory,
    "C_SEMANTIC_TOP3": arm_c_semantic_top3,
    "D_RELEVANCE_X_SUPPORT": arm_d_relevance_x_support,
    "E_THRESHOLD_GATED": arm_e_threshold_gated,
}
