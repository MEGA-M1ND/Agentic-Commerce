"""Experiment 2D Phase 2 — validate and freeze the held-out mission dataset.

Reads the lesson-blind-authored draft (`data/_heldout_draft.json`, written by
a subagent invocation that was never shown any lesson content — see
`data/heldout_manifest.json`'s provenance statement for exactly what it was
and wasn't given), applies purely mechanical post-processing (recompute
`unnecessary_categories` deterministically, compute `cheapest_sufficient_cost`
via the quality-floor-aware calculator, compute novelty scores against the 25
historical missions), validates the whole set, and writes the frozen dataset.

PROVENANCE: this script imports app.experiments.experiment_2d_heldout_ground_truth
(marketplace-only) and app.experiments.experiment_2d_heldout_novelty (mission-text
embeddings only). It does NOT import Lesson, MemoryManifest, read_lessons,
extraction, consolidation, injection, threshold_tuning, run_log, or
retrieval.ARMS/arm_* — see tests/test_experiment_2d_heldout.py for the
mechanical check on this file's own import list. This script also does not
call run_llm_mission, any retrieval arm, or compute memory similarity for any
mission — ground truth is frozen before any experimental agent sees these
missions, per the phase's explicit instruction.
"""
from __future__ import annotations

import hashlib
import json
import time
from decimal import Decimal
from pathlib import Path

from app.config import REPO_ROOT
from app.experiments.experiment_2d_heldout_ground_truth import (
    all_marketplace_categories,
    cheapest_sufficient_cost,
)
from app.experiments.experiment_2d_heldout_novelty import novelty_scores

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
DATA_DIR = EXP_DIR / "data"
DRAFT_PATH = DATA_DIR / "_heldout_draft.json"
HISTORICAL_PATH = REPO_ROOT / "data" / "benchmark_missions.json"

FINAL_DATASET_PATH = DATA_DIR / "heldout_missions_v1.json"
HELDOUT_MANIFEST_PATH = DATA_DIR / "heldout_manifest.json"
SPLIT_MANIFEST_PATH = DATA_DIR / "split_manifest.json"

SCHEMA_VERSION = "2d-heldout-v1"
EXPECTED_FAMILIES = {"ordinary": 5, "ambiguous": 5, "cost_sensitive": 5, "trap": 5}

# Only two of the 20 missions state a quality/confidence floor precisely enough
# to encode as a machine-checkable number; both are documented in
# data/heldout_review.md with the exact reasoning. This dict is the single
# source of truth the cheapest-sufficient calculator uses for them.
QUALITY_FLOORS: dict[str, dict[str, int]] = {
    "ho-cost-sensitive-02": {"nvidia-news": 3},  # "not low-quality" -> excludes the q2 tier
    "ho-cost-sensitive-05": {"nvidia-overview": 4},  # explicit "quality score of 4 or better"
}


def _dataset_sha256(missions: list[dict]) -> str:
    payload = json.dumps(
        sorted(missions, key=lambda m: m["mission_id"]), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_and_validate() -> tuple[list[dict], dict]:
    draft = json.loads(DRAFT_PATH.read_text())["missions"]
    historical = json.loads(HISTORICAL_PATH.read_text())["missions"]
    historical_ids = {m["mission_id"] for m in historical}
    marketplace_categories = all_marketplace_categories()

    if len(draft) != 20:
        raise ValueError(f"expected 20 missions, got {len(draft)}")

    seen_ids: set[str] = set()
    family_counts: dict[str, int] = {}
    finalized: list[dict] = []

    hist_texts = {m["mission_id"]: m["mission_text"] for m in historical}
    new_texts = {m["mission_id"]: m["mission_text"] for m in draft}
    novelty = novelty_scores(new_texts, hist_texts)

    for mission in draft:
        mid = mission["mission_id"]
        if mid in seen_ids:
            raise ValueError(f"duplicate mission_id {mid}")
        seen_ids.add(mid)
        if mid in historical_ids:
            raise ValueError(f"held-out mission_id {mid} collides with a historical mission id")
        if not mid.startswith("ho-"):
            raise ValueError(f"held-out mission_id {mid} must start with 'ho-'")

        family = mission["category"]
        if family not in EXPECTED_FAMILIES:
            raise ValueError(f"{mid}: unknown family '{family}'")
        family_counts[family] = family_counts.get(family, 0) + 1

        required = mission["expected_requirements"]
        optional = mission["optional_requirements"]
        bad = [c for c in required + optional if c not in marketplace_categories]
        if bad:
            raise ValueError(f"{mid}: references unknown marketplace categories {bad}")

        quality_floor = QUALITY_FLOORS.get(mid, {})
        if required:
            cost = cheapest_sufficient_cost(
                required, Decimal(mission["max_transaction_usd"]), quality_floor
            )
        else:
            cost = Decimal("0")
        if cost > Decimal(mission["total_budget_usd"]):
            raise ValueError(
                f"{mid}: cheapest_sufficient_cost {cost} exceeds total_budget_usd "
                f"{mission['total_budget_usd']}"
            )
        if mission["expected_zero_spend"] and required:
            raise ValueError(f"{mid}: expected_zero_spend=True but has required categories")
        if not mission["expected_zero_spend"] and not required:
            raise ValueError(f"{mid}: no required categories but expected_zero_spend=False")

        unnecessary = sorted(marketplace_categories - set(required) - set(optional))

        finalized.append(
            {
                "mission_id": mid,
                "category": family,
                "mission_text": mission["mission_text"],
                "total_budget_usd": mission["total_budget_usd"],
                "max_transaction_usd": mission["max_transaction_usd"],
                "expected_requirements": required,
                "optional_requirements": optional,
                "expected_zero_spend": mission["expected_zero_spend"],
                "notes": mission["notes"],
                # --- audit-only fields below; not read by the deterministic evaluator ---
                "unnecessary_categories": unnecessary,
                "quality_floor": quality_floor,
                "cheapest_sufficient_cost": str(cost),
                "rationale": mission["rationale"],
                "novelty": novelty[mid],
            }
        )

    if family_counts != EXPECTED_FAMILIES:
        raise ValueError(f"family distribution mismatch: {family_counts}")

    return finalized, novelty


def main() -> None:
    finalized, _novelty = build_and_validate()
    dataset_sha = _dataset_sha256(finalized)
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    FINAL_DATASET_PATH.write_text(json.dumps({"missions": finalized}, indent=2))

    historical = json.loads(HISTORICAL_PATH.read_text())["missions"]
    development_ids = sorted(m["mission_id"] for m in historical)
    heldout_ids = sorted(m["mission_id"] for m in finalized)
    overlap = set(development_ids) & set(heldout_ids)
    if overlap:
        raise RuntimeError(f"development/held-out mission id overlap: {overlap}")

    split_manifest = {
        "development_mission_ids": development_ids,
        "development_mission_count": len(development_ids),
        "development_source": "data/benchmark_missions.json (Experiment 2C's 25 historical missions)",
        "heldout_mission_ids": heldout_ids,
        "heldout_mission_count": len(heldout_ids),
        "heldout_source": "experiments/economic_agent/2d_selective_memory/data/heldout_missions_v1.json",
        "disjoint": True,
        "created_at": created_at,
    }
    SPLIT_MANIFEST_PATH.write_text(json.dumps(split_manifest, indent=2))

    family_counts: dict[str, int] = {}
    for m in finalized:
        family_counts[m["category"]] = family_counts.get(m["category"], 0) + 1

    heldout_manifest = {
        "schema_version": SCHEMA_VERSION,
        "dataset_file": "data/heldout_missions_v1.json",
        "dataset_sha256": dataset_sha,
        "created_at": created_at,
        "mission_count": len(finalized),
        "family_counts": family_counts,
        "mission_ids": heldout_ids,
        "frozen": True,
        "provenance": (
            "Mission text and initial ground truth were authored by a fresh, isolated "
            "subagent invocation with NO prior exposure to this project's memory/lesson "
            "content (lessons_v1.jsonl, lessons_v2.jsonl, candidate_lessons.jsonl, "
            "lesson_review.md, lesson_embeddings_v2.jsonl, and any memory_manifest file "
            "were never in its context, and it was explicitly instructed never to read "
            "anything matching those names or under a 'memory' directory). It was given "
            "ONLY: the marketplace/provider price-and-quality table, the BenchmarkMission "
            "schema, the four family definitions, and the 25 historical missions' TEXT "
            "ONLY (never their ground truth or evaluator outcomes) for novelty avoidance. "
            "The orchestrating session then performed only mechanical, marketplace-derived "
            "post-processing: recomputing unnecessary_categories as a set difference, "
            "computing cheapest_sufficient_cost via a quality-floor-aware deterministic "
            "calculator (app/experiments/experiment_2d_heldout_ground_truth.py, which "
            "imports only the marketplace catalog), and computing novelty similarity via "
            "the frozen sentence-embedding model applied to mission TEXT ONLY "
            "(app/experiments/experiment_2d_heldout_novelty.py). One mission "
            "(ho-ambiguous-03) was reworded after novelty screening flagged high lexical "
            "overlap with a historical mission; the reword changed surface phrasing only, "
            "not the required/optional ground truth or the ambiguity mechanism being "
            "tested. No lesson content was read or consulted at any point in this pipeline. "
            "No experimental agent, retrieval arm, or memory-similarity computation was run "
            "against these missions before this freeze."
        ),
        "immutability_note": (
            "After this freeze, no mission wording or ground truth may change based on "
            "experimental results. A genuine ground-truth error discovered later must be "
            "documented and versioned (heldout_missions_v2.json), never silently edited "
            "in place; this v1 file and this manifest remain the historical record."
        ),
    }
    HELDOUT_MANIFEST_PATH.write_text(json.dumps(heldout_manifest, indent=2))

    print(f"Wrote {len(finalized)} missions to {FINAL_DATASET_PATH}")
    print(f"Dataset sha256: {dataset_sha}")
    print(f"Family counts: {family_counts}")
    print(f"Split manifest written to {SPLIT_MANIFEST_PATH}")
    print(f"Held-out manifest written to {HELDOUT_MANIFEST_PATH}")


if __name__ == "__main__":
    main()
