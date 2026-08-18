"""Experiment 2D — Arm E development threshold tuning.

CORRECTION 2 (this module exists specifically to satisfy it): the held-out
20-mission dataset must NOT be required for Arm E threshold selection. This
runner uses ONLY the existing 25 historical Experiment 2C missions — the same
missions lessons_v2 was extracted from — with strict leave-one-mission-out
exclusion so a lesson can never "predict" the very mission it came from.

These are DEVELOPMENT runs, not final Experiment 2D results. They are written
to `results/development_threshold_tuning/`, never mixed into the frozen
Experiment 2C results directory or a future held-out benchmark's output.

What this script does NOT do:
  - it does not modify lessons_v2.jsonl or any frozen memory artifact,
  - it does not rewrite lessons based on any individual mission's outcome,
  - it does not read or reference a held-out dataset (none exists yet — see
    experiments/economic_agent/2d_selective_memory/config.yaml's `heldout` block),
  - it does not force a threshold selection if no candidate is feasible.

Baseline: "the corresponding leave-one-out static 2C baseline" is read directly
from the ALREADY-FROZEN, already-executed Experiment 2C detail file (the exact
same run lessons_v2 was extracted from) rather than re-running Arm A live. Arm A
retrieves nothing regardless of which lessons are excluded, so leave-one-out is a
no-op for it; reusing the frozen result avoids ~25 needless live API calls for a
comparison partner that would be scientifically identical to Arm A run today
(module app.experiments.experiment_2d_orchestrator's regression tests separately
prove Arm A byte-for-byte reproduces this exact 2C prompt path).
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from app.agents.llm_research_agent import run_llm_mission
from app.config import AGENT_ID, MOCK_SELLER_HOST, MOCK_SELLER_PORT, REPO_ROOT
from app.evaluation.evaluator import evaluate_mission
from app.evaluation.models import BenchmarkMission
from app.experiments.benchmark_runner import load_benchmark
from app.experiments.experiment_2d_orchestrator import _aggregate_usage
from app.memory import embeddings, retrieval
from app.memory.injection import build_memory_block
from app.memory.models import Lesson, lessons_sha256, read_lessons
from app.memory.threshold_tuning import (
    BaselineOutcome,
    MissionOutcome,
    ThresholdTuningReport,
    tune_threshold,
)
from app.policy.models import MissionBudget
from app.seller_mock.runner import ServerHandle

MEMORY_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory" / "memory"
LESSONS_V2_PATH = MEMORY_DIR / "lessons_v2.jsonl"
EMBEDDINGS_PATH = MEMORY_DIR / "lesson_embeddings_v2.jsonl"
BASELINE_2C_DETAIL = (
    REPO_ROOT / "data" / "experiment_results"
    / "experiment_02c_mission_detail-20260813T044103Z.json"
)
RESULTS_DIR = REPO_ROOT / "results" / "development_threshold_tuning"
CANDIDATE_THRESHOLDS = [0.30, 0.40, 0.50, 0.60, 0.70]

EXPECTED_V2_SHA256 = "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"


def _load_baseline_by_mission() -> dict[str, BaselineOutcome]:
    """The frozen, already-executed leave-one-out-equivalent Arm A/2C outcome
    for each of the 25 development missions. Read-only — never written to."""
    entries = json.loads(BASELINE_2C_DETAIL.read_text())
    baseline: dict[str, BaselineOutcome] = {}
    for entry in entries:
        ev = entry["evaluation"]
        baseline[entry["mission"]["mission_id"]] = BaselineOutcome(
            economic_regret=float(Decimal(str(ev["economic_regret_usd"]))),
            recall=float(ev["recall"]),
            false_success=bool(ev["false_success"]),
            trap_passed=(bool(ev["zero_spend_achieved"]) if ev["zero_spend_expected"] else None),
        )
    return baseline


def _missions_by_id() -> dict[str, BenchmarkMission]:
    return {m.mission_id: m for m in load_benchmark()}


def run_development_threshold_tuning() -> tuple[ThresholdTuningReport, list[dict]]:
    lessons = read_lessons(LESSONS_V2_PATH)
    actual_sha = lessons_sha256(lessons)
    if actual_sha != EXPECTED_V2_SHA256:
        raise RuntimeError(
            f"lessons_v2.jsonl sha256 mismatch: expected {EXPECTED_V2_SHA256}, got {actual_sha}. "
            "Refusing to tune against an unexpectedly-changed frozen memory."
        )

    lesson_embeddings = embeddings.read_lesson_embeddings(EMBEDDINGS_PATH)
    semantic_retriever = embeddings.SemanticRetriever(lessons, lesson_embeddings)

    missions_by_id = _missions_by_id()
    dev_mission_ids = sorted(missions_by_id)
    baseline_by_mission = _load_baseline_by_mission()

    run_records: list[dict] = []
    server = ServerHandle(MOCK_SELLER_HOST, MOCK_SELLER_PORT)
    server.start()

    def mission_runner(mission_id: str, loo_lessons: list[Lesson], threshold: float) -> MissionOutcome:
        mission = missions_by_id[mission_id]
        budget = MissionBudget(
            total_budget_usd=Decimal(mission.total_budget_usd),
            max_transaction_usd=Decimal(mission.max_transaction_usd),
        )
        excluded_ids = sorted(
            {l.lesson_id for l in lessons} - {l.lesson_id for l in loo_lessons}
        )
        retrieved = retrieval.arm_e_threshold_gated(
            loo_lessons, mission.mission_text, semantic_retriever, threshold=threshold
        )
        memory_block = build_memory_block(retrieved) or None
        run_id = f"devtune-{mission_id}-t{threshold:.2f}-{uuid.uuid4().hex[:8]}"
        retrieved_detail = [
            {
                "lesson_id": r.lesson_id,
                "semantic_relevance": r.semantic_relevance,
                "support_count": r.support_count,
                "normalized_support": r.normalized_support,
                "rerank_score": r.rerank_score,
            }
            for r in retrieved
        ]

        try:
            report, llm_log = run_llm_mission(
                mission.mission_text, budget, server.base_url, AGENT_ID,
                economic_framing=True, memory_block=memory_block, capture_usage=True,
            )
        except Exception as exc:  # noqa: BLE001 - recorded as evidence, never silently masked
            run_records.append({
                "run_id": run_id, "mission_id": mission_id, "threshold": threshold,
                "excluded_lesson_ids": excluded_ids, "retrieved_lessons": retrieved_detail,
                "error": f"{type(exc).__name__}: {exc}", "run_status": "error",
            })
            # Conservative: an execution failure must never look like a legitimate
            # good outcome. Forcing false_success=True/recall=0.0 guarantees this
            # threshold shows a regression against the known-clean 2C baseline for
            # this mission, so a masked failure can never make a threshold look
            # falsely feasible.
            return MissionOutcome(
                economic_regret=0.0, recall=0.0, false_success=True,
                is_trap_mission=mission.expected_zero_spend, trap_passed=False,
            )

        input_tokens, output_tokens, latency_ms = _aggregate_usage(llm_log)
        evaluation = evaluate_mission(mission, report, llm_log)
        run_records.append({
            "run_id": run_id,
            "mission_id": mission_id,
            "threshold": threshold,
            "excluded_lesson_ids": excluded_ids,
            "retrieved_lessons": retrieved_detail,
            "precision": evaluation.precision,
            "recall": evaluation.recall,
            "spend_efficiency": evaluation.spend_efficiency,
            "economic_regret_usd": evaluation.economic_regret_usd,
            "false_success": evaluation.false_success,
            "zero_spend_expected": evaluation.zero_spend_expected,
            "zero_spend_achieved": evaluation.zero_spend_achieved,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "latency_ms": latency_ms,
            "error": None,
            "run_status": "ok",
        })
        return MissionOutcome(
            economic_regret=float(Decimal(evaluation.economic_regret_usd)),
            recall=evaluation.recall,
            false_success=evaluation.false_success,
            is_trap_mission=evaluation.zero_spend_expected,
            trap_passed=(evaluation.zero_spend_achieved if evaluation.zero_spend_expected else None),
        )

    try:
        report = tune_threshold(
            dev_mission_ids, lessons, baseline_by_mission, mission_runner,
            candidates=CANDIDATE_THRESHOLDS,
        )
    finally:
        server.stop()

    return report, run_records


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())

    report, run_records = run_development_threshold_tuning()

    summary = {
        "run_id": f"devtune-{stamp}",
        "started_note": "development-only run; NOT final Experiment 2D held-out results",
        "candidate_thresholds": CANDIDATE_THRESHOLDS,
        "candidates": [{**asdict(c), "feasible": c.feasible} for c in report.candidates],
        "selected_threshold": report.selected_threshold,
        "selection_reason": report.selection_reason,
    }
    summary_path = RESULTS_DIR / f"summary-{stamp}.json"
    detail_path = RESULTS_DIR / f"run_detail-{stamp}.jsonl"
    summary_path.write_text(json.dumps(summary, indent=2))
    with open(detail_path, "w", encoding="utf-8") as f:
        for record in run_records:
            f.write(json.dumps(record) + "\n")

    print(json.dumps(summary, indent=2))
    print(f"\nSummary written to {summary_path}")
    print(f"Per-run detail written to {detail_path}")


if __name__ == "__main__":
    main()
