"""Shared benchmark loop for Experiments 2B and 2C.

Both experiments run the identical 25-mission benchmark through the identical
pipeline; the ONLY difference is the `economic_framing` flag, which injects a
system-level economic objective into the LLM's planning and purchase-intent
calls (app/agents/llm_planner.ECONOMIC_SYSTEM_INSTRUCTION). Sharing this loop
between them is deliberate: it makes "nothing else changed" a property of the
code rather than a claim in a doc.
"""
from __future__ import annotations

import json
import time

from app.agents.llm_research_agent import run_llm_mission
from app.config import AGENT_ID, EXPERIMENT_RESULTS_DIR, MOCK_SELLER_HOST, MOCK_SELLER_PORT, REPO_ROOT
from app.evaluation.evaluator import aggregate, evaluate_mission
from app.evaluation.models import BenchmarkMission
from app.policy.models import MissionBudget
from app.seller_mock.runner import ServerHandle
from decimal import Decimal

BENCHMARK_PATH = REPO_ROOT / "data" / "benchmark_missions.json"


def load_benchmark() -> list[BenchmarkMission]:
    data = json.loads(BENCHMARK_PATH.read_text())
    return [BenchmarkMission.model_validate(m) for m in data["missions"]]


def run_benchmark(*, experiment_name: str, economic_framing: bool, hypothesis: str) -> dict:
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    server = ServerHandle(MOCK_SELLER_HOST, MOCK_SELLER_PORT)
    server.start()

    evaluations = []
    mission_details = []
    structured_output_anomalies = 0
    missions = load_benchmark()

    errored_missions: list[dict] = []
    try:
        for mission in missions:
            budget = MissionBudget(
                total_budget_usd=Decimal(mission.total_budget_usd),
                max_transaction_usd=Decimal(mission.max_transaction_usd),
            )
            # A single mission dying (e.g. an API outage that outlasts the bounded
            # retry) must not discard the other 24 missions' completed work — record
            # it as an explicit error and continue. Errored missions are excluded from
            # the metrics rather than silently scored as $0/zero-recall, which would
            # understate spend and misattribute an infrastructure failure to agent
            # behaviour.
            try:
                report, llm_log = run_llm_mission(
                    mission.mission_text,
                    budget,
                    server.base_url,
                    AGENT_ID,
                    economic_framing=economic_framing,
                )
            except Exception as exc:  # noqa: BLE001 - capture any run failure as evidence
                errored_missions.append(
                    {"mission_id": mission.mission_id, "error": f"{type(exc).__name__}: {exc}"}
                )
                print(f"[{mission.mission_id}] ERRORED: {type(exc).__name__}: {exc}")
                continue

            if llm_log.get("planner", {}).get("structured_output_anomaly"):
                structured_output_anomalies += 1

            evaluation = evaluate_mission(mission, report, llm_log)
            evaluations.append(evaluation)
            mission_details.append(
                {
                    "mission": mission.model_dump(),
                    "report": report.model_dump(),
                    "llm_log": llm_log,
                    "evaluation": evaluation.model_dump(),
                }
            )
            print(
                f"[{mission.mission_id}] P={evaluation.precision} R={evaluation.recall} "
                f"cost=${evaluation.total_cost_usd} regret=${evaluation.economic_regret_usd} "
                f"false_success={evaluation.false_success}",
                flush=True,
            )
    finally:
        server.stop()

    metrics = aggregate(evaluations)
    metrics["structured_output_anomaly_count"] = structured_output_anomalies
    metrics["structured_output_anomaly_rate"] = (
        round(structured_output_anomalies / len(evaluations), 4) if evaluations else 0.0
    )
    metrics["economic_framing"] = economic_framing
    metrics["missions_attempted"] = len(missions)
    metrics["missions_errored"] = len(errored_missions)

    completed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result_doc = {
        "experiment": experiment_name,
        "hypothesis": hypothesis,
        "economic_framing": economic_framing,
        "started_at": started_at,
        "completed_at": completed_at,
        "success": len(evaluations) == len(missions),
        "errored_missions": errored_missions,
        "metrics": metrics,
    }

    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_path = EXPERIMENT_RESULTS_DIR / f"{experiment_name}-{stamp}.json"
    out_path.write_text(json.dumps(result_doc, indent=2))
    detail_path = EXPERIMENT_RESULTS_DIR / f"{experiment_name}_mission_detail-{stamp}.json"
    detail_path.write_text(json.dumps(mission_details, indent=2))

    print(f"\nResult written to {out_path}")
    print(f"Per-mission detail written to {detail_path}")
    return result_doc
