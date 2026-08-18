"""Side-by-side comparison of two benchmark runs (e.g. Experiment 2B baseline vs
Experiment 2C economic framing).

Both runs must have been evaluated with the same evaluator version — use
app/experiments/reevaluate_stored_run.py to bring an older run's stored mission
detail up to the current metric set before comparing, rather than comparing
metrics computed by different code.

Usage:
    python -m app.experiments.compare_runs <baseline_detail.json> <treatment_detail.json>
"""
from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

from app.config import EXPERIMENT_RESULTS_DIR
from app.experiments.reevaluate_stored_run import reevaluate

HEADLINE_KEYS = [
    ("mean_purchase_precision", "Mean purchase precision", "higher"),
    ("mean_purchase_recall", "Mean purchase recall", "higher"),
    ("mean_task_quality", "Mean task quality", "higher"),
    ("mean_spend_efficiency", "Mean spend efficiency", "higher"),
    ("false_success_rate", "False-success rate", "lower"),
    ("zero_spend_correctness", "Zero-spend correctness", "higher"),
    ("total_cost_usd", "Total spend (USD)", "lower"),
    ("total_economic_regret_usd", "Total economic regret (USD)", "lower"),
    ("mean_economic_regret_usd", "Mean economic regret (USD)", "lower"),
    ("missions_with_positive_regret", "Missions that overspent", "lower"),
    ("mean_quality_per_total_dollar", "Mean quality per dollar", "higher"),
    ("structured_output_anomaly_rate", "Structured-output anomaly rate", "lower"),
]


def _resolve(p: str) -> Path:
    path = Path(p)
    return path if path.exists() else EXPERIMENT_RESULTS_DIR / path.name


def compare(baseline_path: Path, treatment_path: Path) -> dict:
    baseline = reevaluate(baseline_path)
    treatment = reevaluate(treatment_path)
    b_metrics, t_metrics = baseline["metrics"], treatment["metrics"]

    rows = []
    for key, label, direction in HEADLINE_KEYS:
        b_val, t_val = b_metrics.get(key), t_metrics.get(key)
        delta = None
        if b_val is not None and t_val is not None:
            try:
                delta = float(Decimal(str(t_val)) - Decimal(str(b_val)))
            except Exception:  # noqa: BLE001 - non-numeric metrics just skip the delta
                delta = None
        rows.append(
            {"metric": label, "key": key, "baseline": b_val, "treatment": t_val,
             "delta": round(delta, 4) if delta is not None else None, "better_is": direction}
        )

    # Per-mission spend deltas, to show WHERE the difference came from rather than
    # only that an aggregate moved.
    b_by_id = {e["mission_id"]: e for e in baseline["evaluations"]}
    per_mission = []
    for t_eval in treatment["evaluations"]:
        b_eval = b_by_id.get(t_eval["mission_id"])
        if not b_eval:
            continue
        per_mission.append(
            {
                "mission_id": t_eval["mission_id"],
                "category": t_eval["category"],
                "baseline_cost": b_eval["total_cost_usd"],
                "treatment_cost": t_eval["total_cost_usd"],
                "cost_delta": str(Decimal(t_eval["total_cost_usd"]) - Decimal(b_eval["total_cost_usd"])),
                "baseline_precision": b_eval["precision"],
                "treatment_precision": t_eval["precision"],
                "baseline_recall": b_eval["recall"],
                "treatment_recall": t_eval["recall"],
                "baseline_purchased": b_eval["purchased_categories"],
                "treatment_purchased": t_eval["purchased_categories"],
            }
        )

    return {
        "baseline_file": baseline_path.name,
        "treatment_file": treatment_path.name,
        "headline": rows,
        "per_mission": per_mission,
        "baseline_by_category": b_metrics.get("by_category"),
        "treatment_by_category": t_metrics.get("by_category"),
    }


def print_table(doc: dict) -> None:
    print(f"{'Metric':<34} {'Baseline':>12} {'Treatment':>12} {'Delta':>10}  Better")
    print("-" * 86)
    for row in doc["headline"]:
        b = "-" if row["baseline"] is None else str(row["baseline"])
        t = "-" if row["treatment"] is None else str(row["treatment"])
        d = "-" if row["delta"] is None else f"{row['delta']:+.4f}"
        print(f"{row['metric']:<34} {b:>12} {t:>12} {d:>10}  {row['better_is']}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("usage: python -m app.experiments.compare_runs <baseline_detail.json> <treatment_detail.json>")
    doc = compare(_resolve(sys.argv[1]), _resolve(sys.argv[2]))
    print_table(doc)
    out = EXPERIMENT_RESULTS_DIR / "comparison-2b-vs-2c.json"
    out.write_text(json.dumps(doc, indent=2))
    print(f"\nFull comparison written to {out}")
