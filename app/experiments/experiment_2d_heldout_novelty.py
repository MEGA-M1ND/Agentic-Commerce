"""Experiment 2D Phase 2 — novelty screening for held-out missions.

Compares each new mission's TEXT ONLY against the 25 historical missions'
TEXT ONLY, using the same frozen sentence-embedding model already used for
retrieval (app.memory.embeddings). This is reuse of a generic, already-frozen
text-embedding utility for an unrelated purpose — it does NOT modify
app.memory.embeddings or any retrieval component, and it never touches lesson
content: `embed_texts`/`cosine` are pure functions of whatever text string
they're given, and the only strings this module ever passes them are mission
texts (new or historical), never a lesson, trigger, or evidence field.

PROVENANCE: imports only `app.memory.embeddings.{cosine, embed_texts}` — no
Lesson/MemoryManifest model, no extraction/consolidation/injection/
threshold_tuning/run_log/retrieval module, and no lesson file path appears
anywhere in this file. See tests/test_experiment_2d_heldout.py for the
mechanical check.
"""
from __future__ import annotations

from app.memory.embeddings import cosine, embed_texts


def novelty_scores(
    new_mission_texts: dict[str, str], historical_mission_texts: dict[str, str]
) -> dict[str, dict]:
    """For each new mission, find its closest historical mission by cosine
    similarity of mission TEXT ONLY. Returns
    {mission_id: {"closest_historical_mission_id": str, "similarity_score": float}}."""
    new_ids = list(new_mission_texts)
    hist_ids = list(historical_mission_texts)
    new_vecs = embed_texts([new_mission_texts[i] for i in new_ids])
    hist_vecs = embed_texts([historical_mission_texts[i] for i in hist_ids])

    results: dict[str, dict] = {}
    for mission_id, vec in zip(new_ids, new_vecs):
        best_id, best_sim = None, -1.0
        for hist_id, hvec in zip(hist_ids, hist_vecs):
            sim = cosine(vec, hvec)
            if sim > best_sim:
                best_id, best_sim = hist_id, sim
        results[mission_id] = {
            "closest_historical_mission_id": best_id,
            "similarity_score": round(best_sim, 4),
        }
    return results
