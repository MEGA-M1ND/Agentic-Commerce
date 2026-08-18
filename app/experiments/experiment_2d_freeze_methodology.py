"""Experiment 2D — freeze the Phase 1 methodology manifest.

Run only AFTER development threshold tuning
(experiment_2d_development_tuning.py) has completed. Assembles the seven
values the correction requires frozen — lessons_v2 sha256, embedding model
identity, lesson embedding artifact sha256, similarity metric, the Arm D
rerank equation, the selected Arm E threshold (or its infeasibility), and the
Experiment 2D config sha256 — into one immutable manifest.

After this freeze, none of these values may be changed based on held-out
performance (they were tuned/selected using development data only, before the
held-out set exists).
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from app.config import REPO_ROOT
from app.memory import embeddings
from app.memory.models import lessons_sha256, read_lessons

MEMORY_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory" / "memory"
CONFIG_PATH = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory" / "config.yaml"
LESSONS_V2_PATH = MEMORY_DIR / "lessons_v2.jsonl"
EMBEDDINGS_ARTIFACT_PATH = MEMORY_DIR / "lesson_embeddings_v2.jsonl"
EMBEDDING_MANIFEST_PATH = MEMORY_DIR / "embedding_manifest.json"
RESULTS_DIR = REPO_ROOT / "results" / "development_threshold_tuning"
OUT_PATH = MEMORY_DIR / "methodology_manifest.json"

ARM_D_RERANK_EQUATION = (
    "rerank_score = semantic_relevance * normalized_support, where "
    "normalized_support = lesson.support_count / max(support_count across active lessons)"
)


def _latest_devtune_summary() -> Path | None:
    summaries = sorted(RESULTS_DIR.glob("summary-*.json"))
    return summaries[-1] if summaries else None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    lessons_v2_sha = lessons_sha256(read_lessons(LESSONS_V2_PATH))
    embedding_manifest = json.loads(EMBEDDING_MANIFEST_PATH.read_text())
    artifact_sha = embedding_manifest["artifact_sha256"]

    summary_path = _latest_devtune_summary()
    if summary_path is None:
        raise RuntimeError(
            "No development threshold-tuning summary found under "
            f"{RESULTS_DIR} — run experiment_2d_development_tuning.py first."
        )
    devtune_summary = json.loads(summary_path.read_text())

    manifest = {
        "experiment": "2D",
        "phase": "1",
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "lessons_v2_sha256": lessons_v2_sha,
        "embedding": {
            "model": embeddings.EMBEDDING_MODEL_ID,
            "model_revision": embeddings.EMBEDDING_MODEL_REVISION,
            "dim": embeddings.EMBEDDING_DIM,
            "normalized": embeddings.NORMALIZED,
            "similarity_metric": embeddings.SIMILARITY_METRIC,
            "artifact_file": str(EMBEDDINGS_ARTIFACT_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
            "artifact_sha256": artifact_sha,
        },
        "arm_d_rerank_equation": ARM_D_RERANK_EQUATION,
        "arm_e_threshold": {
            "selected": devtune_summary["selected_threshold"],
            "status": "feasible" if devtune_summary["selected_threshold"] is not None else "development-infeasible",
            "selection_reason": devtune_summary["selection_reason"],
            "candidates_evaluated": devtune_summary["candidate_thresholds"],
            "development_run_summary_file": str(summary_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        },
        "config_sha256": _sha256_file(CONFIG_PATH),
        "immutability_note": (
            "Frozen after development-data-only tuning (leave-one-mission-out over the "
            "25 historical Experiment 2C missions). None of the values above may be "
            "changed based on held-out performance once the held-out set is generated."
        ),
    }
    OUT_PATH.write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))
    print(f"\nMethodology manifest written to {OUT_PATH}")


if __name__ == "__main__":
    main()
