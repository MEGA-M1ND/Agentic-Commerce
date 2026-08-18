"""Track 2 Phase 2, Task 2 — requirement-recovery threshold calibration sweep.

Evaluates candidate thresholds against calibration_dataset.py's hand-labeled
pairs (never against real architecture-arm output) using the REAL frozen
embedding model (evaluators/semantic_similarity.py) -- this is what actually
calibrates the production threshold, not a fake similarity function.

Selection rule: maximize F1; on a tie, prefer the higher-precision threshold,
because a false "recovered" verdict inflates an architecture's apparent
capability, which is the worse of the two error types here.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from experiments.coding_agents.stage_aware_architecture.evaluators.calibration.calibration_dataset import (
    flat_pairs,
)
from experiments.coding_agents.stage_aware_architecture.evaluators.semantic_similarity import (
    similarity,
)

CALIBRATION_DIR = Path(__file__).resolve().parent
CANDIDATE_THRESHOLDS = [0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65]

DATASET_PATH = CALIBRATION_DIR / "calibration_dataset.json"
RESULTS_PATH = CALIBRATION_DIR / "calibration_results.json"
MANIFEST_PATH = CALIBRATION_DIR / "calibration_manifest.json"


def _dataset_sha256(pairs: list[dict]) -> str:
    payload = json.dumps(pairs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def evaluate_threshold(pairs: list[dict], scores: list[float], threshold: float) -> dict:
    tp = fp = tn = fn = 0
    false_positives = []
    false_negatives = []
    for pair, score in zip(pairs, scores):
        predicted = "recovered" if score >= threshold else "not_recovered"
        actual = pair["human_label"]
        if predicted == "recovered" and actual == "recovered":
            tp += 1
        elif predicted == "recovered" and actual == "not_recovered":
            fp += 1
            false_positives.append({**pair, "similarity_score": score})
        elif predicted == "not_recovered" and actual == "not_recovered":
            tn += 1
        else:
            fn += 1
            false_negatives.append({**pair, "similarity_score": score})

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * precision * recall / (precision + recall)) if precision and recall and (precision + recall) else 0.0

    return {
        "threshold": threshold,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "f1": round(f1, 4),
        "false_positives": false_positives,
        "false_negatives": false_negatives,
    }


def select_threshold(results: list[dict]) -> tuple[float, str]:
    best = max(results, key=lambda r: (r["f1"], r["precision"] if r["precision"] is not None else 0.0))
    tied = [r for r in results if r["f1"] == best["f1"]]
    if len(tied) > 1:
        best = max(tied, key=lambda r: r["precision"] if r["precision"] is not None else 0.0)
        reason = (
            f"F1 tied at {best['f1']} among {len(tied)} candidates "
            f"({[r['threshold'] for r in tied]}); selected {best['threshold']} for higher precision "
            f"({best['precision']}) -- a false 'recovered' verdict would inflate the architecture's "
            f"apparent capability, so precision is the tiebreaker."
        )
    else:
        reason = f"threshold {best['threshold']} uniquely maximizes F1 ({best['f1']})."
    return best["threshold"], reason


def main() -> None:
    pairs = flat_pairs()
    dataset_sha = _dataset_sha256(pairs)
    DATASET_PATH.write_text(json.dumps(pairs, indent=2))

    # Compute each pair's similarity ONCE against the real frozen model, reused
    # across every candidate threshold (the model call is the same regardless
    # of threshold -- only the decision boundary changes).
    scores = [similarity(p["hidden_requirement"], p["candidate_statement"]) for p in pairs]

    results = [evaluate_threshold(pairs, scores, t) for t in CANDIDATE_THRESHOLDS]
    RESULTS_PATH.write_text(json.dumps(results, indent=2))

    selected_threshold, reason = select_threshold(results)

    manifest = {
        "schema_version": "track2-calibration-v1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset_sha256": dataset_sha,
        "dataset_size": len(pairs),
        "candidate_thresholds": CANDIDATE_THRESHOLDS,
        "selected_threshold": selected_threshold,
        "selection_reason": reason,
        "selection_rule": "maximize F1; tie-break on higher precision",
        "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
        "embedding_model_revision": "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        "note": (
            "Calibration pairs are hand-authored, using real eligible hidden requirements "
            "(BEHAVIORAL_REQUIREMENT/CONSTRAINT from hidden_requirement_audit.json) paired with "
            "hand-written candidate statements across 7 categories. This dataset does NOT use any "
            "output from an actual architecture-arm run -- Phase 1's arms have never been run "
            "against the frozen 12-task benchmark. Frozen before any Phase 2+ benchmark execution; "
            "must not be re-tuned after seeing real run results."
        ),
        "immutability_note": (
            "This threshold is frozen. It may not be changed based on Phase 2+ benchmark results."
        ),
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2))

    print(f"Dataset: {len(pairs)} pairs, sha256={dataset_sha}")
    for r in results:
        print(f"  threshold={r['threshold']:.2f}  P={r['precision']}  R={r['recall']}  F1={r['f1']}  "
              f"(tp={r['tp']} fp={r['fp']} tn={r['tn']} fn={r['fn']})")
    print(f"Selected threshold: {selected_threshold}")
    print(f"Reason: {reason}")
    print(f"Wrote {DATASET_PATH}, {RESULTS_PATH}, {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
