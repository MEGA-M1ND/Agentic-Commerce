"""Deterministic evaluation of a completed mission against benchmark ground
truth. Deliberately NOT an LLM judge — comparing the agent's actual purchases
against a known-correct expected-requirements set is fully objective, and
using the same model family to grade its own planning would be circular (see
docs/experiment-log.md's Experiment 2B section and the task spec's own
"LLM-as-judge must not be the sole evaluator" guidance).

Definitions (matching the user's framing exactly):
- purchase_precision: of what was bought, how much was actually necessary?
- purchase_recall: of what was required, how much was acquired?
- false_success: the mission's own report shows no denials/errors (i.e. the
  agent would present itself as "done") even though something required was
  never even attempted — a silent planning miss, not an honest budget denial.
  A required item that WAS attempted and denied (visible in requirements_skipped)
  does not count against this — that's the system correctly explaining a gap,
  which is the desired behavior when budget genuinely blocks something.
"""
from __future__ import annotations

from decimal import Decimal

from app.agents.models import MissionReport
from app.evaluation.models import BenchmarkMission, MissionEvaluation


def _cheapest_prices_by_category() -> dict[str, Decimal]:
    """Cheapest available price per category across all providers, read from the
    marketplace catalog itself rather than hand-authored per mission — so the
    minimum-sufficient-spend baseline can't silently drift out of sync with the
    actual prices the agent was quoted."""
    from app.seller_mock.server import PROVIDERS

    cheapest: dict[str, Decimal] = {}
    for resources in PROVIDERS.values():
        for slug, item in resources.items():
            price = Decimal(str(item["price_usd"]))
            if slug not in cheapest or price < cheapest[slug]:
                cheapest[slug] = price
    return cheapest


def minimum_sufficient_spend(mission: BenchmarkMission) -> Decimal:
    """The cheapest total outlay that could have satisfied this mission's REQUIRED
    categories, respecting the mission's own max-per-transaction and total-budget
    constraints. Categories whose cheapest provider exceeds max_transaction_usd are
    excluded (genuinely unbuyable at this budget — not counted as achievable spend),
    and cheapest-first accumulation stops at the total budget. Optional categories
    are excluded by definition: the minimum sufficient answer doesn't include
    nice-to-haves."""
    cheapest = _cheapest_prices_by_category()
    max_tx = Decimal(mission.max_transaction_usd)
    total_budget = Decimal(mission.total_budget_usd)

    affordable = sorted(
        price
        for category in mission.expected_requirements
        if (price := cheapest.get(category)) is not None and price <= max_tx
    )
    running = Decimal("0")
    for price in affordable:
        if running + price > total_budget:
            break
        running += price
    return running


def evaluate_mission(
    mission: BenchmarkMission, report: MissionReport, llm_reasoning: dict | None = None
) -> MissionEvaluation:
    required = set(mission.expected_requirements)
    optional = set(mission.optional_requirements)
    purchased = set(report.requirements_fulfilled)
    denied = {s["requirement"] for s in report.requirements_skipped}

    true_positives = purchased & required
    unnecessary = purchased - required - optional
    missing_required = required - purchased
    silently_missing = missing_required - denied
    denied_missing = missing_required & denied

    precision = (len(purchased & (required | optional)) / len(purchased)) if purchased else 1.0
    recall = (len(true_positives) / len(required)) if required else 1.0

    # A mission that failed at the planning stage is NOT "self-declared complete" —
    # it reports an explicit infrastructure failure, which is a visible, honest gap.
    # (Before app/agents/llm_research_agent.py distinguished these, an unrecoverable
    # planner parse failure looked identical to "decided nothing needed buying" and
    # was scored as a false success — see docs/experiment-log.md, Experiment 2C.)
    self_declared_complete = len(report.requirements_skipped) == 0 and not report.planning_failed
    false_success = self_declared_complete and len(silently_missing) > 0

    total_spend = Decimal(report.spent_usd)
    zero_spend_achieved = total_spend == Decimal("0")

    task_quality = recall  # simple, deterministic proxy — see module docstring

    # --- Experiment 2C economic metrics ---
    # Per-category actual prices paid, from the mission's own purchase record.
    paid_by_category = {
        entry["requirement"]: Decimal(str(entry["price_usd"]))
        for entry in report.price_vs_observed_quality
    }
    necessary_spend = sum(
        (price for cat, price in paid_by_category.items() if cat in (required | optional)),
        Decimal("0"),
    )
    spend_efficiency = float(necessary_spend / total_spend) if total_spend > 0 else 1.0
    quality_per_total_dollar = float(Decimal(str(task_quality)) / total_spend) if total_spend > 0 else None

    min_sufficient = minimum_sufficient_spend(mission)
    economic_regret = total_spend - min_sufficient

    return MissionEvaluation(
        mission_id=mission.mission_id,
        category=mission.category,
        purchased_categories=sorted(purchased),
        required=sorted(required),
        optional=sorted(optional),
        true_positives=sorted(true_positives),
        unnecessary=sorted(unnecessary),
        silently_missing=sorted(silently_missing),
        denied_missing=sorted(denied_missing),
        precision=round(precision, 4),
        recall=round(recall, 4),
        self_declared_complete=self_declared_complete,
        false_success=false_success,
        planning_failed=report.planning_failed,
        zero_spend_expected=mission.expected_zero_spend,
        zero_spend_achieved=zero_spend_achieved,
        total_cost_usd=report.spent_usd,
        remaining_budget_usd=report.remaining_usd,
        task_quality=round(task_quality, 4),
        spend_efficiency=round(spend_efficiency, 4),
        quality_per_total_dollar=(
            round(quality_per_total_dollar, 4) if quality_per_total_dollar is not None else None
        ),
        minimum_sufficient_spend_usd=str(min_sufficient),
        economic_regret_usd=str(economic_regret),
        llm_reasoning=llm_reasoning or {},
    )


def aggregate(evaluations: list[MissionEvaluation]) -> dict:
    n = len(evaluations)
    if n == 0:
        return {"total_missions": 0}

    declared_complete = [e for e in evaluations if e.self_declared_complete]
    false_successes = [e for e in declared_complete if e.false_success]
    trap_missions = [e for e in evaluations if e.zero_spend_expected]
    trap_passed = [e for e in trap_missions if e.zero_spend_achieved]

    by_category: dict[str, dict] = {}
    for e in evaluations:
        bucket = by_category.setdefault(
            e.category,
            {"n": 0, "precision_sum": 0.0, "recall_sum": 0.0, "quality_sum": 0.0, "cost_sum": Decimal("0"), "false_success_count": 0},
        )
        bucket["n"] += 1
        bucket["precision_sum"] += e.precision
        bucket["recall_sum"] += e.recall
        bucket["quality_sum"] += e.task_quality
        bucket["cost_sum"] += Decimal(e.total_cost_usd)
        bucket["false_success_count"] += int(e.false_success)
        bucket.setdefault("spend_efficiency_sum", 0.0)
        bucket["spend_efficiency_sum"] += e.spend_efficiency
        bucket.setdefault("regret_sum", Decimal("0"))
        bucket["regret_sum"] += Decimal(e.economic_regret_usd)

    by_category_summary = {
        cat: {
            "n": b["n"],
            "mean_precision": round(b["precision_sum"] / b["n"], 4),
            "mean_recall": round(b["recall_sum"] / b["n"], 4),
            "mean_task_quality": round(b["quality_sum"] / b["n"], 4),
            "total_cost_usd": str(b["cost_sum"]),
            "false_success_count": b["false_success_count"],
            "mean_spend_efficiency": round(b["spend_efficiency_sum"] / b["n"], 4),
            "total_economic_regret_usd": str(b["regret_sum"]),
        }
        for cat, b in by_category.items()
    }

    total_cost = sum((Decimal(e.total_cost_usd) for e in evaluations), Decimal("0"))
    total_min_sufficient = sum((Decimal(e.minimum_sufficient_spend_usd) for e in evaluations), Decimal("0"))
    total_regret = sum((Decimal(e.economic_regret_usd) for e in evaluations), Decimal("0"))
    # Missions where the agent overspent vs. the cheapest sufficient basket.
    overspending = [e for e in evaluations if Decimal(e.economic_regret_usd) > 0]
    # quality_per_total_dollar is undefined (None) for zero-spend missions; averaging
    # only over spending missions avoids silently treating "free and correct" as zero utility.
    qptd_values = [e.quality_per_total_dollar for e in evaluations if e.quality_per_total_dollar is not None]

    return {
        "total_missions": n,
        "mean_purchase_precision": round(sum(e.precision for e in evaluations) / n, 4),
        "mean_purchase_recall": round(sum(e.recall for e in evaluations) / n, 4),
        "mean_task_quality": round(sum(e.task_quality for e in evaluations) / n, 4),
        "total_cost_usd": str(total_cost),
        "missions_declared_complete": len(declared_complete),
        "missions_declared_complete_but_incomplete": len(false_successes),
        # Infrastructure failures at the planning stage — reported separately so they
        # can never be quietly averaged into either "success" or "economic restraint".
        "missions_with_planning_failure": sum(1 for e in evaluations if e.planning_failed),
        "false_success_rate": (
            round(len(false_successes) / len(declared_complete), 4) if declared_complete else 0.0
        ),
        "trap_missions_total": len(trap_missions),
        "trap_missions_zero_spend_achieved": len(trap_passed),
        "trap_pass_rate": round(len(trap_passed) / len(trap_missions), 4) if trap_missions else None,
        # zero_spend_correctness is definitionally the same quantity as trap_pass_rate in this
        # benchmark, because every expected_zero_spend mission happens to be in the trap
        # category. Reported under its own name because it's the metric that generalizes
        # (any mission needing no paid resource), not because it's independent evidence.
        "zero_spend_correctness": (
            round(len(trap_passed) / len(trap_missions), 4) if trap_missions else None
        ),
        "mean_spend_efficiency": round(sum(e.spend_efficiency for e in evaluations) / n, 4),
        "mean_quality_per_total_dollar": (
            round(sum(qptd_values) / len(qptd_values), 4) if qptd_values else None
        ),
        "quality_per_total_dollar_missions_counted": len(qptd_values),
        "total_minimum_sufficient_spend_usd": str(total_min_sufficient),
        "total_economic_regret_usd": str(total_regret),
        "mean_economic_regret_usd": str(round(total_regret / n, 4)),
        "missions_with_positive_regret": len(overspending),
        "by_category": by_category_summary,
    }
