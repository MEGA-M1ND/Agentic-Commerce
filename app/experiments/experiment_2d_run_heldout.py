"""Experiment 2D Phase 3 — final held-out benchmark execution.

Executes the frozen `results/final_heldout/execution_schedule.json` exactly
as persisted (never regenerated, never reordered) against the frozen
held-out dataset. Reuses the existing, already-regression-tested
`run_2d_mission` orchestrator (app/experiments/experiment_2d_orchestrator.py)
for arm dispatch/retrieval/memory injection, and the existing frozen
evaluator (app/evaluation/evaluator.py) for scoring — nothing about either
is modified here.

Runs are executed in MATCHED BLOCKS: for each (mission, repetition) block,
all 5 arms run back to back in the block's pre-randomized order, before
moving to the next block. Every completed or failed run is appended to
run_detail.jsonl immediately, so a mid-run crash never discards prior work.
"""
from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path

from app.agents.llm_research_agent import run_llm_mission  # noqa: F401 (re-exported for run_2d_mission's monkeypatch target)
from app.config import AGENT_ID, MOCK_SELLER_HOST, MOCK_SELLER_PORT, REPO_ROOT
from app.evaluation.evaluator import evaluate_mission
from app.evaluation.models import BenchmarkMission
from app.experiments.experiment_2d_orchestrator import run_2d_mission
from app.memory import embeddings
from app.memory.models import Lesson, lessons_sha256, read_lessons
from app.policy.models import MissionBudget
from app.seller_mock.runner import ServerHandle

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
MEMORY_DIR = EXP_DIR / "memory"
LESSONS_V2_PATH = MEMORY_DIR / "lessons_v2.jsonl"
EMBEDDINGS_PATH = MEMORY_DIR / "lesson_embeddings_v2.jsonl"
HELDOUT_PATH = EXP_DIR / "data" / "heldout_missions_v1.json"
RESULTS_DIR = REPO_ROOT / "results" / "final_heldout"
SCHEDULE_PATH = RESULTS_DIR / "execution_schedule.json"
RUN_DETAIL_PATH = RESULTS_DIR / "run_detail.jsonl"

EXPECTED_LESSONS_V2_SHA256 = "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9"
EXPECTED_EMBEDDING_ARTIFACT_SHA256 = "089c59eddb9df41b27dbf9807eaffff33d5b7e4a5cf1f67a8e17f9dda7ae49da"
MEMORY_VERSION = "v2"
ARM_E_THRESHOLD = 0.6
MODEL_PARAMETERS = {
    "planner_max_tokens": 1024,
    "purchase_intent_max_tokens": 512,
    "temperature": "not set (API default) -- unchanged from 2B/2C/2D-development",
    "tool_choice": "forced (single named tool per call)",
}


def _verify_frozen_inputs(lessons: list[Lesson]) -> None:
    actual_lessons_sha = lessons_sha256(lessons)
    if actual_lessons_sha != EXPECTED_LESSONS_V2_SHA256:
        raise RuntimeError(f"lessons_v2 sha256 mismatch: {actual_lessons_sha}")
    embedding_manifest = json.loads((MEMORY_DIR / "embedding_manifest.json").read_text())
    if embedding_manifest["artifact_sha256"] != EXPECTED_EMBEDDING_ARTIFACT_SHA256:
        raise RuntimeError("embedding artifact sha256 mismatch")


def _already_completed_run_ids() -> set[str]:
    if not RUN_DETAIL_PATH.exists():
        return set()
    done = set()
    with open(RUN_DETAIL_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                done.add(json.loads(line)["run_id"])
    return done


def main() -> None:
    schedule = json.loads(SCHEDULE_PATH.read_text())
    missions = {m["mission_id"]: m for m in json.loads(HELDOUT_PATH.read_text())["missions"]}
    lessons = read_lessons(LESSONS_V2_PATH)
    _verify_frozen_inputs(lessons)
    lesson_embeddings = embeddings.read_lesson_embeddings(EMBEDDINGS_PATH)
    retriever = embeddings.SemanticRetriever(lessons, lesson_embeddings)

    already_done = _already_completed_run_ids()
    print(f"{len(already_done)} runs already recorded; resuming where left off." if already_done else "Starting fresh.")

    server = ServerHandle(MOCK_SELLER_HOST, MOCK_SELLER_PORT)
    server.start()

    total_runs = schedule["total_mission_runs"]
    completed = len(already_done)
    try:
        for block in schedule["blocks"]:
            mission_id = block["mission_id"]
            repetition = block["repetition"]
            arm_order = block["arm_order"]
            mission = missions[mission_id]
            benchmark_mission = BenchmarkMission.model_validate(mission)

            for position, arm in enumerate(arm_order, start=1):
                run_id = f"{mission_id}__{arm}__rep{repetition}"
                if run_id in already_done:
                    continue

                budget = MissionBudget(
                    total_budget_usd=Decimal(mission["total_budget_usd"]),
                    max_transaction_usd=Decimal(mission["max_transaction_usd"]),
                )

                t0 = time.perf_counter()
                report, llm_log, run_log = run_2d_mission(
                    arm=arm,
                    mission_id=mission_id,
                    mission_text=mission["mission_text"],
                    budget=budget,
                    base_url=server.base_url,
                    agent_id=AGENT_ID,
                    lessons=lessons,
                    retriever=retriever,
                    memory_version=MEMORY_VERSION,
                    memory_sha256=EXPECTED_LESSONS_V2_SHA256,
                    # Only functionally used by the orchestrator for E_THRESHOLD_GATED, but
                    # passing None for other arms keeps the recorded run_log.threshold field
                    # accurate (not just harmlessly unused) for A/B/C/D.
                    threshold=ARM_E_THRESHOLD if arm == "E_THRESHOLD_GATED" else None,
                    repeat=repetition,
                )
                wall_ms = round((time.perf_counter() - t0) * 1000, 2)

                record = {
                    "run_id": run_id,
                    "mission_id": mission_id,
                    "family": mission["category"],
                    "arm": arm,
                    "repetition": repetition,
                    "execution_order_in_block": position,
                    "block_arm_order": arm_order,
                    "model": "claude-sonnet-5",
                    "model_parameters": MODEL_PARAMETERS,
                    "memory_version": run_log.memory_version,
                    "memory_sha256": run_log.memory_sha256,
                    "threshold": run_log.threshold,
                    "retrieved_lessons": [r.model_dump() for r in run_log.retrieved_lessons],
                    "memory_block_present": run_log.memory_block_present,
                    "prompt_hash": run_log.prompt_hash,
                    "structured_output_anomaly": run_log.structured_output_anomaly,
                    "planning_failed": run_log.planning_failed,
                    "input_tokens": run_log.input_tokens,
                    "output_tokens": run_log.output_tokens,
                    "total_tokens": (
                        (run_log.input_tokens or 0) + (run_log.output_tokens or 0)
                        if run_log.input_tokens is not None else None
                    ),
                    "latency_ms": run_log.latency_ms,
                    "wall_clock_ms": wall_ms,
                    "transient_retry_count": None,
                    "run_status": run_log.run_status,
                    "error": run_log.error,
                    "run_success": run_log.run_status == "ok",
                }

                if report is not None:
                    evaluation = evaluate_mission(benchmark_mission, report, llm_log)
                    record.update({
                        "purchase_trajectory": {
                            "transactions": report.transactions,
                            "requirements_fulfilled": report.requirements_fulfilled,
                            "requirements_skipped": report.requirements_skipped,
                            "price_vs_observed_quality": report.price_vs_observed_quality,
                            "final_answer": report.final_answer,
                        },
                        "selected_providers": sorted({
                            t.get("merchant") for t in report.transactions if t.get("merchant")
                        }),
                        "purchased_categories": report.requirements_fulfilled,
                        "denials": report.requirements_skipped,
                        "planner_reasoning": llm_log.get("planner") if llm_log else None,
                        "purchase_intent_reasoning": llm_log.get("purchase_intents") if llm_log else None,
                        "total_spend_usd": report.spent_usd,
                        "precision": evaluation.precision,
                        "recall": evaluation.recall,
                        "spend_efficiency": evaluation.spend_efficiency,
                        "economic_regret_usd": evaluation.economic_regret_usd,
                        "false_success": evaluation.false_success,
                        "self_declared_complete": evaluation.self_declared_complete,
                        "zero_spend_expected": evaluation.zero_spend_expected,
                        "zero_spend_achieved": evaluation.zero_spend_achieved,
                        "minimum_sufficient_spend_usd": evaluation.minimum_sufficient_spend_usd,
                        "unnecessary_purchases": evaluation.unnecessary,
                        "silently_missing": evaluation.silently_missing,
                        "denied_missing": evaluation.denied_missing,
                    })
                else:
                    record.update({
                        "purchase_trajectory": None, "selected_providers": [], "purchased_categories": [],
                        "denials": [], "planner_reasoning": None, "purchase_intent_reasoning": None,
                        "total_spend_usd": None, "precision": None, "recall": None, "spend_efficiency": None,
                        "economic_regret_usd": None, "false_success": None, "self_declared_complete": None,
                        "zero_spend_expected": mission["expected_zero_spend"], "zero_spend_achieved": None,
                        "minimum_sufficient_spend_usd": None, "unnecessary_purchases": None,
                        "silently_missing": None, "denied_missing": None,
                    })

                with open(RUN_DETAIL_PATH, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record) + "\n")

                completed += 1
                status_flag = "OK" if record["run_success"] else "FAILED"
                print(
                    f"[{completed}/{total_runs}] {run_id} {status_flag} "
                    f"P={record.get('precision')} R={record.get('recall')} "
                    f"spend=${record.get('total_spend_usd')}",
                    flush=True,
                )
    finally:
        server.stop()

    print(f"\nDone. {completed}/{total_runs} runs recorded in {RUN_DETAIL_PATH}")


if __name__ == "__main__":
    main()
