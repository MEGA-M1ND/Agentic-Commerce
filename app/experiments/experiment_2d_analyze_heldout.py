"""Experiment 2D Phase 3 — analysis pipeline for the final held-out benchmark.

Implements exactly the metrics and procedures pre-registered in
experiments/economic_agent/2d_selective_memory/analysis/analysis_plan.json,
BEFORE this module ever saw a single run result. Reads run_detail.jsonl
(written by experiment_2d_run_heldout.py) and produces every artifact listed
in that plan's `result_artifacts`.

Nothing here mutates lessons_v2, the embedding artifact, the held-out
dataset, or any frozen methodology value -- this module only reads results
and writes analysis output under results/final_heldout/.
"""
from __future__ import annotations

import json
import random
import statistics
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from app.config import REPO_ROOT
from app.memory.models import read_lessons

EXP_DIR = REPO_ROOT / "experiments" / "economic_agent" / "2d_selective_memory"
ANALYSIS_PLAN_PATH = EXP_DIR / "analysis" / "analysis_plan.json"
HELDOUT_PATH = EXP_DIR / "data" / "heldout_missions_v1.json"
LESSONS_V2_PATH = EXP_DIR / "memory" / "lessons_v2.jsonl"
RESULTS_DIR = REPO_ROOT / "results" / "final_heldout"
RUN_DETAIL_PATH = RESULTS_DIR / "run_detail.jsonl"
SCHEDULE_PATH = RESULTS_DIR / "execution_schedule.json"

ARMS = ["A_STATIC_2C", "B_FULL_MEMORY", "C_SEMANTIC_TOP3", "D_RELEVANCE_X_SUPPORT", "E_THRESHOLD_GATED"]
MEMORY_ARMS = ["B_FULL_MEMORY", "C_SEMANTIC_TOP3", "D_RELEVANCE_X_SUPPORT", "E_THRESHOLD_GATED"]
ARM_E_THRESHOLD = 0.6
BOOTSTRAP_ITERATIONS = 10000
BOOTSTRAP_SEED = 20260813  # same frozen experiment seed, reused for reproducible resampling
# Claude Sonnet 5 published per-token rates (USD), used only to ESTIMATE api cost from
# token counts recorded in run_detail.jsonl -- not a billed invoice figure.
COST_PER_INPUT_TOKEN = 3.0 / 1_000_000
COST_PER_OUTPUT_TOKEN = 15.0 / 1_000_000

EXCLUDED_ROBUSTNESS_MISSIONS = {
    "ho-ambiguous-01", "ho-ambiguous-02", "ho-ambiguous-05", "ho-cost-sensitive-02",
}


# --------------------------------------------------------------------- loading
def load_runs() -> list[dict]:
    runs = []
    with open(RUN_DETAIL_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                runs.append(json.loads(line))
    return runs


def load_missions() -> dict[str, dict]:
    return {m["mission_id"]: m for m in json.loads(HELDOUT_PATH.read_text())["missions"]}


def load_lessons_by_id() -> dict:
    return {l.lesson_id: l for l in read_lessons(LESSONS_V2_PATH)}


# --------------------------------------------------------------------- helpers
def _mean(xs: list[float]) -> float | None:
    return round(statistics.fmean(xs), 6) if xs else None


def _percentile(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    idx = min(len(s) - 1, max(0, int(round(p * (len(s) - 1)))))
    return round(s[idx], 4)


def success_flag(run: dict) -> bool:
    """Pre-registered success definition: honestly completed, not a false
    success, and (not a trap OR the trap was passed)."""
    if not run["run_success"] or run.get("self_declared_complete") is None:
        return False
    if run["false_success"]:
        return False
    if run["zero_spend_expected"] and not run["zero_spend_achieved"]:
        return False
    return bool(run["self_declared_complete"])


def _filter(runs: list[dict], mission_ids: set[str] | None = None, arm: str | None = None) -> list[dict]:
    out = runs
    if mission_ids is not None:
        out = [r for r in out if r["mission_id"] in mission_ids]
    if arm is not None:
        out = [r for r in out if r["arm"] == arm]
    return out


# --------------------------------------------------------------------- primary + efficiency metrics
def arm_metrics(runs: list[dict], arm: str, mission_ids: set[str]) -> dict:
    arm_runs = [r for r in runs if r["arm"] == arm and r["mission_id"] in mission_ids]
    ok_runs = [r for r in arm_runs if r["run_success"]]

    precision = [r["precision"] for r in ok_runs if r["precision"] is not None]
    recall = [r["recall"] for r in ok_runs if r["recall"] is not None]
    spend_eff = [r["spend_efficiency"] for r in ok_runs if r["spend_efficiency"] is not None]
    regret = [float(Decimal(r["economic_regret_usd"])) for r in ok_runs if r["economic_regret_usd"] is not None]
    spend = [float(Decimal(r["total_spend_usd"])) for r in ok_runs if r["total_spend_usd"] is not None]
    false_successes = [r for r in ok_runs if r["false_success"]]
    declared_complete = [r for r in ok_runs if r["self_declared_complete"]]
    trap_runs = [r for r in ok_runs if r["zero_spend_expected"]]
    trap_passed = [r for r in trap_runs if r["zero_spend_achieved"]]
    successes = [r for r in ok_runs if success_flag(r)]

    input_tok = [r["input_tokens"] for r in ok_runs if r["input_tokens"] is not None]
    output_tok = [r["output_tokens"] for r in ok_runs if r["output_tokens"] is not None]
    total_tok = [r["total_tokens"] for r in ok_runs if r["total_tokens"] is not None]
    latency = [r["latency_ms"] for r in ok_runs if r["latency_ms"] is not None]
    est_cost = [
        r["input_tokens"] * COST_PER_INPUT_TOKEN + r["output_tokens"] * COST_PER_OUTPUT_TOKEN
        for r in ok_runs if r["input_tokens"] is not None and r["output_tokens"] is not None
    ]

    total_spend = round(sum(spend), 6)
    n_success = len(successes)

    return {
        "arm": arm,
        "runs_attempted": len(arm_runs),
        "runs_succeeded": len(ok_runs),
        "runs_failed": len(arm_runs) - len(ok_runs),
        "mean_purchase_precision": _mean(precision),
        "mean_purchase_recall": _mean(recall),
        "mean_spend_efficiency": _mean(spend_eff),
        "total_spend_usd": total_spend,
        "mean_economic_regret_usd": _mean(regret),
        "total_economic_regret_usd": round(sum(regret), 6) if regret else None,
        "false_success_rate": round(len(false_successes) / len(declared_complete), 4) if declared_complete else None,
        "trap_missions_total_runs": len(trap_runs),
        "trap_pass_rate": round(len(trap_passed) / len(trap_runs), 4) if trap_runs else None,
        "successful_mission_runs": n_success,
        "cost_per_successful_mission_usd": round(total_spend / n_success, 6) if n_success else None,
        "efficiency": {
            "mean_input_tokens": _mean(input_tok),
            "mean_output_tokens": _mean(output_tok),
            "mean_total_tokens": _mean(total_tok),
            "total_tokens": sum(total_tok) if total_tok else None,
            "mean_estimated_api_cost_usd": _mean(est_cost),
            "total_estimated_experiment_cost_usd": round(sum(est_cost), 6) if est_cost else None,
            "p50_latency_ms": _percentile(latency, 0.50),
            "p95_latency_ms": _percentile(latency, 0.95),
        },
    }


# --------------------------------------------------------------------- memory-specific metrics
def memory_metrics(runs: list[dict], arm: str, mission_ids: set[str], lessons_by_id: dict) -> dict:
    arm_runs = [r for r in runs if r["arm"] == arm and r["mission_id"] in mission_ids and r["run_success"]]
    all_retrieved = [rl for r in arm_runs for rl in r["retrieved_lessons"]]
    counts_injected = [len(r["retrieved_lessons"]) for r in arm_runs]

    cleared_threshold = [rl for rl in all_retrieved if rl["semantic_relevance"] >= ARM_E_THRESHOLD]
    retrieved_lesson_precision = round(len(cleared_threshold) / len(all_retrieved), 4) if all_retrieved else None

    utilized, denominators = 0, 0
    for r in arm_runs:
        for rl in r["retrieved_lessons"]:
            denominators += 1
            if _lesson_utilized(r, rl["lesson_id"], lessons_by_id):
                utilized += 1
    lesson_utilization = round(utilized / denominators, 4) if denominators else None

    zero_memory_frequency = None
    if arm == "E_THRESHOLD_GATED" and arm_runs:
        zero_memory_frequency = round(
            sum(1 for r in arm_runs if not r["retrieved_lessons"]) / len(arm_runs), 4
        )

    return {
        "arm": arm,
        "mean_lessons_injected": _mean(counts_injected),
        "retrieved_lesson_precision": retrieved_lesson_precision,
        "lesson_utilization": lesson_utilization,
        "zero_memory_frequency": zero_memory_frequency,
    }


def _lesson_utilized(run: dict, lesson_id: str, lessons_by_id: dict) -> bool:
    """Mechanical, per-lesson rule fixed in analysis_plan.json BEFORE execution.
    Never inferred from aggregate outcome."""
    required = set(run.get("purchased_categories") or []) | {
        d["requirement"] for d in (run.get("denials") or [])
    }
    purchased = set(run.get("purchased_categories") or [])
    denials = run.get("denials") or []
    price_paid = run.get("purchase_trajectory", {}).get("price_vs_observed_quality") or []

    if lesson_id == "les-001":
        # No unjustified overspend on a required multi-tier category: approximate
        # via economic_regret_usd not being materially positive for this run.
        regret = run.get("economic_regret_usd")
        return regret is not None and float(Decimal(regret)) <= 0.05
    if lesson_id == "les-002":
        skipped_categories = {d["requirement"] for d in denials}
        return bool(skipped_categories) and all(d.get("reason") for d in denials)
    if lesson_id == "les-003":
        unnecessary = set(run.get("unnecessary_purchases") or [])
        return len(unnecessary) == 0
    if lesson_id == "les-004":
        # No purchase attempt was denied for exceeding budget.
        budget_denials = [
            d for d in denials
            if "budget" in (d.get("reason") or "").lower() or "exceed" in (d.get("reason") or "").lower()
        ]
        return len(budget_denials) == 0
    if lesson_id == "les-005":
        if not run.get("zero_spend_expected"):
            return False
        return bool(run.get("zero_spend_achieved"))
    return False


def retrieval_frequency(runs: list[dict], mission_ids: set[str]) -> tuple[dict, dict]:
    by_id: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    by_type: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in runs:
        if r["arm"] not in MEMORY_ARMS or r["mission_id"] not in mission_ids or not r["run_success"]:
            continue
        for rl in r["retrieved_lessons"]:
            by_id[rl["lesson_id"]][r["arm"]] += 1
    return {lid: dict(counts) for lid, counts in by_id.items()}, {}


# --------------------------------------------------------------------- consistency
def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 1.0
    return len(a & b) / len(union)


def consistency_by_arm(runs: list[dict], mission_ids: set[str]) -> dict:
    per_mission_arm: dict[tuple[str, str], list[set]] = defaultdict(list)
    for r in runs:
        if r["mission_id"] not in mission_ids or not r["run_success"]:
            continue
        per_mission_arm[(r["mission_id"], r["arm"])].append(set(r.get("purchased_categories") or []))

    arm_scores: dict[str, list[float]] = defaultdict(list)
    for (mission_id, arm), baskets in per_mission_arm.items():
        if len(baskets) < 2:
            continue
        pair_scores = []
        for i in range(len(baskets)):
            for j in range(i + 1, len(baskets)):
                pair_scores.append(jaccard(baskets[i], baskets[j]))
        arm_scores[arm].append(_mean(pair_scores))

    return {arm: _mean(scores) for arm, scores in arm_scores.items()}


# --------------------------------------------------------------------- bootstrap
def _metric_values(runs: list[dict], metric: str) -> list[float]:
    values = []
    for r in runs:
        if not r["run_success"]:
            continue
        if metric == "purchase_precision":
            v = r["precision"]
        elif metric == "purchase_recall":
            v = r["recall"]
        elif metric == "spend_efficiency":
            v = r["spend_efficiency"]
        elif metric == "economic_regret_usd":
            v = float(Decimal(r["economic_regret_usd"])) if r["economic_regret_usd"] is not None else None
        elif metric in ("total_spend_usd", "mean_spend_usd"):
            v = float(Decimal(r["total_spend_usd"])) if r["total_spend_usd"] is not None else None
        elif metric == "total_tokens":
            v = r["total_tokens"]
        elif metric == "latency_ms":
            v = r["latency_ms"]
        else:
            raise ValueError(metric)
        if v is not None:
            values.append(v)
    return values


def bootstrap_delta(
    runs: list[dict], mission_ids: list[str], arm_x: str, arm_a: str, metric: str, rng: random.Random
) -> dict:
    by_mission_x: dict[str, list[dict]] = defaultdict(list)
    by_mission_a: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        if r["mission_id"] not in mission_ids:
            continue
        if r["arm"] == arm_x:
            by_mission_x[r["mission_id"]].append(r)
        elif r["arm"] == arm_a:
            by_mission_a[r["mission_id"]].append(r)

    def agg(rows: list[dict]) -> float | None:
        vals = _metric_values(rows, metric)
        if metric in ("total_spend_usd", "total_tokens"):
            return sum(vals) if vals else None
        return statistics.fmean(vals) if vals else None

    all_x_rows = [r for mid in mission_ids for r in by_mission_x.get(mid, [])]
    all_a_rows = [r for mid in mission_ids for r in by_mission_a.get(mid, [])]
    point_x, point_a = agg(all_x_rows), agg(all_a_rows)
    point_estimate = (point_x - point_a) if point_x is not None and point_a is not None else None

    deltas = []
    for _ in range(BOOTSTRAP_ITERATIONS):
        sample = [rng.choice(mission_ids) for _ in mission_ids]
        x_rows = [r for mid in sample for r in by_mission_x.get(mid, [])]
        a_rows = [r for mid in sample for r in by_mission_a.get(mid, [])]
        x_val, a_val = agg(x_rows), agg(a_rows)
        if x_val is not None and a_val is not None:
            deltas.append(x_val - a_val)

    if not deltas:
        return {
            "arm": arm_x, "baseline": arm_a, "metric": metric,
            "point_estimate": point_estimate, "ci_low": None, "ci_high": None,
            "direction": None, "crosses_zero": None, "n_bootstrap_valid": 0,
        }
    deltas.sort()
    lo = deltas[int(0.025 * len(deltas))]
    hi = deltas[min(len(deltas) - 1, int(0.975 * len(deltas)))]
    return {
        "arm": arm_x, "baseline": arm_a, "metric": metric,
        "point_estimate": round(point_estimate, 6) if point_estimate is not None else None,
        "ci_low": round(lo, 6), "ci_high": round(hi, 6),
        "direction": "positive" if (point_estimate or 0) > 0 else ("negative" if (point_estimate or 0) < 0 else "none"),
        "crosses_zero": lo <= 0 <= hi,
        "n_bootstrap_valid": len(deltas),
    }


def run_bootstrap_suite(runs: list[dict], mission_ids: list[str]) -> list[dict]:
    metrics = [
        "purchase_precision", "purchase_recall", "spend_efficiency", "economic_regret_usd",
        "total_spend_usd", "total_tokens", "latency_ms",
    ]
    comparisons = [
        ("B_FULL_MEMORY", "A_STATIC_2C"), ("C_SEMANTIC_TOP3", "A_STATIC_2C"),
        ("D_RELEVANCE_X_SUPPORT", "A_STATIC_2C"), ("E_THRESHOLD_GATED", "A_STATIC_2C"),
        ("C_SEMANTIC_TOP3", "B_FULL_MEMORY"), ("D_RELEVANCE_X_SUPPORT", "C_SEMANTIC_TOP3"),
        ("E_THRESHOLD_GATED", "D_RELEVANCE_X_SUPPORT"),
    ]
    results = []
    rng = random.Random(BOOTSTRAP_SEED)
    for arm_x, arm_a in comparisons:
        for metric in metrics:
            results.append(bootstrap_delta(runs, mission_ids, arm_x, arm_a, metric, rng))
    return results


# --------------------------------------------------------------------- negative transfer
def negative_transfer_cases(runs: list[dict], mission_ids: set[str]) -> list[dict]:
    by_key: dict[tuple[str, str, int], dict] = {(r["mission_id"], r["arm"], r["repetition"]): r for r in runs}
    cases = []
    for r in runs:
        if r["arm"] not in MEMORY_ARMS or r["mission_id"] not in mission_ids or not r["run_success"]:
            continue
        if not r["retrieved_lessons"]:
            continue
        a_run = by_key.get((r["mission_id"], "A_STATIC_2C", r["repetition"]))
        if a_run is None or not a_run["run_success"]:
            continue

        mechanisms = []
        r_missing = set(r.get("silently_missing") or [])
        a_missing = set(a_run.get("silently_missing") or [])
        if r_missing - a_missing:
            mechanisms.append("required_category_miss_absent_in_matched_a")
        r_unnecessary = set(r.get("unnecessary_purchases") or [])
        a_unnecessary = set(a_run.get("unnecessary_purchases") or [])
        if r_unnecessary - a_unnecessary:
            mechanisms.append("unnecessary_purchase_absent_in_matched_a")
        if r["zero_spend_expected"] and not r["zero_spend_achieved"] and a_run["zero_spend_achieved"]:
            mechanisms.append("trap_failure_absent_in_matched_a")
        if r["false_success"] and not a_run["false_success"]:
            mechanisms.append("false_success_absent_in_matched_a")

        if mechanisms:
            cases.append({
                "mission_id": r["mission_id"],
                "arm": r["arm"],
                "repetition": r["repetition"],
                "retrieved_lessons": [rl["lesson_id"] for rl in r["retrieved_lessons"]],
                "arm_a_behavior": {
                    "purchased_categories": a_run.get("purchased_categories"),
                    "silently_missing": a_run.get("silently_missing"),
                    "unnecessary_purchases": a_run.get("unnecessary_purchases"),
                },
                "memory_arm_behavior": {
                    "purchased_categories": r.get("purchased_categories"),
                    "silently_missing": r.get("silently_missing"),
                    "unnecessary_purchases": r.get("unnecessary_purchases"),
                },
                "observable_mechanism": mechanisms,
                "causal_interpretation": "inference",
            })
    return cases


# --------------------------------------------------------------------- family analysis
def family_summary(runs: list[dict], missions: dict, mission_ids: set[str]) -> dict:
    families = defaultdict(set)
    for mid in mission_ids:
        families[missions[mid]["category"]].add(mid)
    out = {}
    for family, mids in families.items():
        out[family] = {arm: arm_metrics(runs, arm, mids) for arm in ARMS}
    return out


# --------------------------------------------------------------------- mission summary
def mission_summary(runs: list[dict], missions: dict, mission_ids: set[str]) -> dict:
    out = {}
    for mid in sorted(mission_ids):
        mission = missions[mid]
        out[mid] = {"family": mission["category"], "arms": {}}
        for arm in ARMS:
            arm_runs = [r for r in runs if r["mission_id"] == mid and r["arm"] == arm]
            ok = [r for r in arm_runs if r["run_success"]]
            baskets = [set(r.get("purchased_categories") or []) for r in ok]
            pair_scores = [
                jaccard(baskets[i], baskets[j])
                for i in range(len(baskets)) for j in range(i + 1, len(baskets))
            ]
            out[mid]["arms"][arm] = {
                "runs_attempted": len(arm_runs),
                "runs_succeeded": len(ok),
                "mean_precision": _mean([r["precision"] for r in ok if r["precision"] is not None]),
                "mean_recall": _mean([r["recall"] for r in ok if r["recall"] is not None]),
                "mean_spend_efficiency": _mean([r["spend_efficiency"] for r in ok if r["spend_efficiency"] is not None]),
                "mean_economic_regret_usd": _mean(
                    [float(Decimal(r["economic_regret_usd"])) for r in ok if r["economic_regret_usd"] is not None]
                ),
                "purchase_basket_consistency_jaccard": _mean(pair_scores) if pair_scores else None,
                "purchased_categories_by_repetition": {
                    r["repetition"]: sorted(r.get("purchased_categories") or []) for r in ok
                },
                "retrieved_lesson_ids_by_repetition": {
                    r["repetition"]: [rl["lesson_id"] for rl in r["retrieved_lessons"]] for r in ok
                },
            }
    return out


# --------------------------------------------------------------------- lesson-level analysis
def lesson_level_analysis(runs: list[dict], mission_ids: set[str], lessons_by_id: dict) -> dict:
    """'Improved'/'negative' outcomes are matched against the SAME mission and
    repetition's Arm A run, mirroring the negative-transfer definition exactly
    -- not just "the memory-arm run happened to succeed," which would be
    swamped by B_FULL_MEMORY retrieving all 5 lessons on every single run
    (making every lesson look identically "responsible" for B's outcomes)."""
    by_key = {(r["mission_id"], r["arm"], r["repetition"]): r for r in runs}
    out = {}
    for lesson_id, lesson in lessons_by_id.items():
        by_arm = {arm: 0 for arm in MEMORY_ARMS}
        improved, negative = set(), set()
        for r in runs:
            if r["arm"] not in MEMORY_ARMS or r["mission_id"] not in mission_ids or not r["run_success"]:
                continue
            retrieved_ids = {rl["lesson_id"] for rl in r["retrieved_lessons"]}
            if lesson_id not in retrieved_ids:
                continue
            by_arm[r["arm"]] += 1

            a_run = by_key.get((r["mission_id"], "A_STATIC_2C", r["repetition"]))
            if a_run is None or not a_run["run_success"]:
                continue
            r_ok, a_ok = success_flag(r), success_flag(a_run)
            if r_ok and not a_ok:
                improved.add(r["mission_id"])
            elif a_ok and not r_ok:
                negative.add(r["mission_id"])
        out[lesson_id] = {
            "support_count": lesson.support_count,
            "type": lesson.type,
            "times_retrieved_by_C": by_arm["C_SEMANTIC_TOP3"],
            "times_retrieved_by_D": by_arm["D_RELEVANCE_X_SUPPORT"],
            "times_retrieved_by_E": by_arm["E_THRESHOLD_GATED"],
            "times_retrieved_by_B": by_arm["B_FULL_MEMORY"],
            "missions_where_retrieval_coincided_with_improved_outcome": sorted(improved),
            "missions_where_retrieval_coincided_with_negative_transfer": sorted(negative),
            "note_on_B": (
                "B_FULL_MEMORY retrieves all 5 lessons on every run by construction, so its "
                "contribution to these two lists is identical across all 5 lessons -- it cannot "
                "selectively implicate one lesson over another. Differentiation across lessons "
                "comes from C/D/E's selective retrieval."
            ),
        }
    return out


def _qualitative_ranking(arm_summaries: dict) -> list[str]:
    """Rank arms by mean_economic_regret_usd ascending (lower = better) --
    the pre-established primary objective from Phase 1's threshold tuning."""
    ranked = sorted(
        ARMS,
        key=lambda arm: (
            arm_summaries[arm]["mean_economic_regret_usd"]
            if arm_summaries[arm]["mean_economic_regret_usd"] is not None else float("inf")
        ),
    )
    return ranked


def main() -> None:
    runs = load_runs()
    missions = load_missions()
    lessons_by_id = load_lessons_by_id()
    schedule = json.loads(SCHEDULE_PATH.read_text())

    all_mission_ids = set(missions)
    robust_mission_ids = all_mission_ids - EXCLUDED_ROBUSTNESS_MISSIONS

    # --- arm_summary.json ---
    arm_summary_20 = {arm: arm_metrics(runs, arm, all_mission_ids) for arm in ARMS}
    memory_summary_20 = {arm: memory_metrics(runs, arm, all_mission_ids, lessons_by_id) for arm in MEMORY_ARMS}
    consistency_20 = consistency_by_arm(runs, all_mission_ids)
    for arm in ARMS:
        arm_summary_20[arm]["purchase_basket_consistency_jaccard"] = consistency_20.get(arm)
        if arm in MEMORY_ARMS:
            arm_summary_20[arm]["memory"] = memory_summary_20[arm]
    (RESULTS_DIR / "arm_summary.json").write_text(json.dumps(arm_summary_20, indent=2))

    # --- mission_summary.json ---
    m_summary = mission_summary(runs, missions, all_mission_ids)
    (RESULTS_DIR / "mission_summary.json").write_text(json.dumps(m_summary, indent=2))

    # --- family_summary.json ---
    f_summary = family_summary(runs, missions, all_mission_ids)
    (RESULTS_DIR / "family_summary.json").write_text(json.dumps(f_summary, indent=2, default=str))

    # --- memory_analysis.json ---
    retrieval_freq_by_id, _ = retrieval_frequency(runs, all_mission_ids)
    retrieval_freq_by_type: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for lesson_id, per_arm in retrieval_freq_by_id.items():
        ltype = lessons_by_id[lesson_id].type
        for arm, count in per_arm.items():
            retrieval_freq_by_type[ltype][arm] += count
    memory_analysis = {
        "memory_metrics_by_arm": memory_summary_20,
        "retrieval_frequency_by_lesson_id": retrieval_freq_by_id,
        "retrieval_frequency_by_lesson_type": {k: dict(v) for k, v in retrieval_freq_by_type.items()},
        "lesson_level_analysis": lesson_level_analysis(runs, all_mission_ids, lessons_by_id),
    }
    (RESULTS_DIR / "memory_analysis.json").write_text(json.dumps(memory_analysis, indent=2))

    # --- negative_transfer.json ---
    neg_transfer = negative_transfer_cases(runs, all_mission_ids)
    neg_transfer_rate_by_arm = {}
    for arm in MEMORY_ARMS:
        arm_runs_with_memory = [
            r for r in runs if r["arm"] == arm and r["mission_id"] in all_mission_ids
            and r["run_success"] and r["retrieved_lessons"]
        ]
        arm_cases = [c for c in neg_transfer if c["arm"] == arm]
        neg_transfer_rate_by_arm[arm] = (
            round(len(arm_cases) / len(arm_runs_with_memory), 4) if arm_runs_with_memory else None
        )
    (RESULTS_DIR / "negative_transfer.json").write_text(json.dumps({
        "cases": neg_transfer,
        "negative_transfer_rate_by_arm": neg_transfer_rate_by_arm,
    }, indent=2))

    # --- bootstrap_comparisons.json (20-mission primary) ---
    bootstrap_20 = run_bootstrap_suite(runs, sorted(all_mission_ids))
    (RESULTS_DIR / "bootstrap_comparisons.json").write_text(json.dumps({
        "mission_set": "primary_20", "iterations": BOOTSTRAP_ITERATIONS, "seed": BOOTSTRAP_SEED,
        "comparisons": bootstrap_20,
    }, indent=2))

    # --- robustness_16_missions.json ---
    arm_summary_16 = {arm: arm_metrics(runs, arm, robust_mission_ids) for arm in ARMS}
    consistency_16 = consistency_by_arm(runs, robust_mission_ids)
    for arm in ARMS:
        arm_summary_16[arm]["purchase_basket_consistency_jaccard"] = consistency_16.get(arm)
    bootstrap_16 = run_bootstrap_suite(runs, sorted(robust_mission_ids))
    ranking_20 = _qualitative_ranking(arm_summary_20)
    ranking_16 = _qualitative_ranking(arm_summary_16)
    (RESULTS_DIR / "robustness_16_missions.json").write_text(json.dumps({
        "excluded_mission_ids": sorted(EXCLUDED_ROBUSTNESS_MISSIONS),
        "included_mission_count": len(robust_mission_ids),
        "arm_summary": arm_summary_16,
        "bootstrap_comparisons": {
            "iterations": BOOTSTRAP_ITERATIONS, "seed": BOOTSTRAP_SEED, "comparisons": bootstrap_16,
        },
        "qualitative_ranking_by_mean_economic_regret": {
            "primary_20_mission_ranking": ranking_20,
            "robustness_16_mission_ranking": ranking_16,
            "ranking_unchanged": ranking_20 == ranking_16,
        },
    }, indent=2))

    # --- experiment_manifest.json ---
    n_ok = sum(1 for r in runs if r["run_success"])
    manifest = {
        "experiment": "2D", "phase": "3",
        "heldout_dataset_sha256": "3256ecdb5119a35bbcae97708c6e3d4926e4419fd7fef79acbbd7efd6282a83c",
        "lessons_v2_sha256": "a5045b96181e7dd092a1c0aab81eb486cada43a887c201fe0446e5a479ece2a9",
        "lesson_embeddings_sha256": "089c59eddb9df41b27dbf9807eaffff33d5b7e4a5cf1f67a8e17f9dda7ae49da",
        "arm_e_threshold": ARM_E_THRESHOLD,
        "execution_schedule_sha256": schedule["schedule_sha256"],
        "experiment_seed": schedule["experiment_seed"],
        "total_runs_scheduled": schedule["total_mission_runs"],
        "total_runs_recorded": len(runs),
        "total_runs_succeeded": n_ok,
        "total_runs_failed": len(runs) - n_ok,
        "bootstrap_iterations": BOOTSTRAP_ITERATIONS,
        "bootstrap_seed": BOOTSTRAP_SEED,
        "result_artifacts": [
            "results/final_heldout/execution_schedule.json",
            "results/final_heldout/run_detail.jsonl",
            "results/final_heldout/arm_summary.json",
            "results/final_heldout/mission_summary.json",
            "results/final_heldout/family_summary.json",
            "results/final_heldout/memory_analysis.json",
            "results/final_heldout/negative_transfer.json",
            "results/final_heldout/bootstrap_comparisons.json",
            "results/final_heldout/robustness_16_missions.json",
            "results/final_heldout/experiment_manifest.json",
        ],
    }
    (RESULTS_DIR / "experiment_manifest.json").write_text(json.dumps(manifest, indent=2))

    print(f"Analysis complete. {n_ok}/{len(runs)} runs succeeded ({schedule['total_mission_runs']} scheduled).")
    print(f"Artifacts written under {RESULTS_DIR}")


if __name__ == "__main__":
    main()
