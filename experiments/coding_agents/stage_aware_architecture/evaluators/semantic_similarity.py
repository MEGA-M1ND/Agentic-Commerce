"""Track 2 — frozen local semantic-similarity utility, used by the
requirement-recovery and plan-coverage scorers so neither has to fall back to
lexical (substring/keyword) matching, which the research design explicitly
forbids for requirement recovery.

Deliberately independent of Track 1's app/memory/embeddings.py (same
technique — a frozen local sentence-embedding model, cosine similarity — but
a separate, small implementation, consistent with this track's independence
from app.*). Loaded lazily and offline-after-first-download, identical
discipline to Track 1.
"""
from __future__ import annotations

import math
import os

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"

_model = None


def _load_model():
    global _model
    if _model is None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(MODEL_ID, revision=MODEL_REVISION, local_files_only=True)
        _model.eval()
    return _model


def embed(texts: list[str]) -> list[list[float]]:
    model = _load_model()
    vectors = model.encode(list(texts), normalize_embeddings=True, convert_to_numpy=True)
    return [v.tolist() for v in vectors]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return round(dot / (norm_a * norm_b), 6)


def similarity(a: str, b: str) -> float:
    """Convenience single-pair similarity. Prefer `embed` + `cosine` directly
    when scoring many pairs against a fixed set (avoids re-embedding)."""
    vecs = embed([a, b])
    return cosine(vecs[0], vecs[1])
