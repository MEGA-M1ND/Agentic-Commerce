"""Recompute evaluation metrics over a STORED mission-detail file, without
re-running any LLM calls.

Needed because Experiment 2C added four economic metrics (spend_efficiency,
quality_per_total_dollar, economic_regret, zero_spend_correctness) that didn't
exist when Experiment 2B ran. Re-running 2B to get them would cost another ~100
API calls AND re-roll the model's non-determinism, making the 2B-vs-2C
comparison noisier rather than cleaner. Evaluation is a pure function of the
stored mission reports plus the marketplace catalog, so recomputing offline is
both free and exactly reproducible.

Usage:
    python -m app.experiments.reevaluate_stored_run <mission_detail_file.json>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.agents.models import MissionReport
from app.config import EXPERIMENT_RESULTS_DIR
from app.evaluation.evaluator import aggregate, evaluate_mission
from app.evaluation.models import BenchmarkMission


def reevaluate(detail_path: Path) -> dict:
    details = json.loads(detail_path.read_text())
    evaluations = []
    anomalies = 0
    for entry in details:
        mission = BenchmarkMission.model_validate(entry["mission"])
        report = MissionReport.model_validate(entry["report"])
        llm_log = entry.get("llm_log", {})
        if llm_log.get("planner", {}).get("structured_output_anomaly"):
            anomalies += 1
        evaluations.append(evaluate_mission(mission, report, llm_log))

    metrics = aggregate(evaluations)
    metrics["structured_output_anomaly_count"] = anomalies
    metrics["structured_output_anomaly_rate"] = round(anomalies / len(details), 4) if details else 0.0
    return {
        "source_file": detail_path.name,
        "reevaluated_missions": len(evaluations),
        "metrics": metrics,
        "evaluations": [e.model_dump() for e in evaluations],
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: python -m app.experiments.reevaluate_stored_run <mission_detail_file.json>")
    path = Path(sys.argv[1])
    if not path.is_absolute():
        candidate = EXPERIMENT_RESULTS_DIR / path.name
        path = path if path.exists() else candidate
    doc = reevaluate(path)
    out = EXPERIMENT_RESULTS_DIR / f"reevaluated-{path.stem}.json"
    out.write_text(json.dumps(doc, indent=2))
    print(json.dumps(doc["metrics"], indent=2))
    print(f"\nWritten to {out}")
