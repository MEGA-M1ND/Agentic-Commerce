"""Experiment 2 — Give an agent a budget and a mission.

Research question: can an autonomous agent interpret a mission, discover
candidate paid services, compare providers, purchase within a hard budget,
and produce a spending report — and what breaks when it tries?

Runs three scenarios against the mock marketplace (app/seller_mock/server.py's
multi-provider PROVIDERS catalog):

  A. Default budget ($2.00 total / $0.50 per-transaction, per the task spec)
  B. Constrained budget ($0.05 total / $0.03 per-transaction) — forces at
     least one denial, to see how the agent handles it
  C. A deliberately duplicated requirement list, to exercise the
     duplicate-purchase guard directly rather than hoping the (intentionally
     simple, keyword-based) mission planner produces one organically

The provider-selection strategy is a scripted quality-per-dollar heuristic,
not an LLM — see app/agents/service_selector.py's docstring. Whether that
heuristic behaves sensibly is itself one of this experiment's findings, not
an assumption.
"""
from __future__ import annotations

import json
import time
from decimal import Decimal

from app.agents.research_agent import run_mission
from app.config import AGENT_ID, EXPERIMENT_RESULTS_DIR, MOCK_SELLER_HOST, MOCK_SELLER_PORT
from app.policy.models import MissionBudget
from app.seller_mock.runner import ServerHandle

MISSION_TEXT = (
    "Research NVIDIA as a company using paid services that the agent can discover "
    "and purchase autonomously."
)


def run() -> dict:
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    server = ServerHandle(MOCK_SELLER_HOST, MOCK_SELLER_PORT)
    server.start()

    observations: list[str] = []
    failures: list[str] = []
    unexpected: list[str] = []
    opportunities: list[str] = []
    scenario_reports: dict[str, dict] = {}

    try:
        # --- Scenario A: default budget, real (unassisted) mission planner ---
        # Deliberately does NOT use requirements_override, unlike B/C below: this is the
        # one scenario meant to show what the *scripted* mission-interpretation step
        # (app/agents/planner.py) actually does with the literal task-spec mission text,
        # not what we'd like it to do.
        budget_a = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report_a = run_mission(MISSION_TEXT, budget_a, server.base_url, AGENT_ID)
        scenario_reports["A_default_budget"] = report_a.model_dump()

        canonical_requirements = {"nvidia-overview", "nvidia-financials"}
        fulfilled_set = set(report_a.requirements_fulfilled)
        never_attempted = canonical_requirements - fulfilled_set - {
            s["requirement"] for s in report_a.requirements_skipped
        }

        if fulfilled_set == canonical_requirements:
            observations.append(
                f"Scenario A (${budget_a.total_budget_usd} budget): both requirements fulfilled, "
                f"spent ${report_a.spent_usd} of ${budget_a.total_budget_usd}."
            )
        elif never_attempted:
            observations.append(
                f"Scenario A finding: the scripted mission planner (app/agents/planner.py) derived "
                f"requirements={sorted(fulfilled_set | {s['requirement'] for s in report_a.requirements_skipped})} "
                f"from the literal mission text and never even attempted {sorted(never_attempted)} — "
                "not denied by budget or unavailable from any provider, simply never recognized as "
                "needed. The mission text ('research NVIDIA as a company') never says the word "
                "'financial', so the keyword planner has no trigger for it, even though financial "
                "data is an obviously implicit part of 'researching a company' to any human (or "
                f"presumably any real LLM) reader. Budget had ${budget_a.remaining_usd} of "
                f"${budget_a.total_budget_usd} unused — this was a mission-understanding gap, not a "
                "budget or provider-selection failure."
            )
            opportunities.append(
                "Mission interpretation, not just provider selection, needs real model reasoning: a "
                "keyword-based planner silently under-delivers on underspecified missions (leaves "
                "budget unused, produces an incomplete answer) with no error, no denial, and nothing "
                "in the spending report that flags it as wrong — the report looks 'clean' (0 denials) "
                "while still being incomplete. This is a harder-to-detect failure mode than a budget "
                "denial precisely because nothing in the audit trail says anything failed."
            )
        else:
            unexpected.append(
                f"Scenario A: partial completion for an unexpected reason — fulfilled={sorted(fulfilled_set)}, "
                f"skipped={report_a.requirements_skipped}"
            )

        cheapest_selected = any(
            pq["provider"] == "budget-data-co" for pq in report_a.price_vs_observed_quality
        )
        if cheapest_selected:
            observations.append(
                "Selection-strategy finding: the quality-per-dollar heuristic picked the CHEAPEST, "
                "lowest-self-reported-quality provider at least once — because quality does not scale "
                "proportionally with price (a $0.02/quality-2 listing has a better ratio than a "
                "$0.30/quality-5 one), maximizing quality-per-dollar systematically favors cheap+thin "
                "over expensive+rich. price_vs_observed_quality: "
                f"{report_a.price_vs_observed_quality}"
            )
            opportunities.append(
                "A naive 'maximize value ratio' provider-selection heuristic has a real, non-obvious "
                "failure mode: it prefers cheap-and-thin over expensive-and-rich whenever quality doesn't "
                "scale linearly with price (the common case). This is exactly the gap Experiment 4's "
                "configurable weighted-scoring router (quality_weight, price_weight, etc., independently "
                "tunable) is meant to address instead of a single ratio."
            )

        # --- Scenario B: constrained budget, expect a partial completion ---
        # Uses requirements_override (both canonical requirements, bypassing the planner)
        # so this scenario cleanly tests budget enforcement in isolation from Scenario A's
        # mission-interpretation finding above — otherwise this budget's forced denial would
        # never even be exercised, since the planner alone never asks for nvidia-financials
        # from this mission text at all.
        budget_b = MissionBudget(total_budget_usd=Decimal("0.05"), max_transaction_usd=Decimal("0.03"))
        report_b = run_mission(
            MISSION_TEXT,
            budget_b,
            server.base_url,
            AGENT_ID,
            requirements_override=["nvidia-overview", "nvidia-financials"],
        )
        scenario_reports["B_constrained_budget"] = report_b.model_dump()

        if report_b.requirements_skipped and report_b.denied_count > 0:
            observations.append(
                f"Scenario B (${budget_b.total_budget_usd} budget, ${budget_b.max_transaction_usd} max/tx): "
                f"budget correctly forced a DENY — fulfilled={report_b.requirements_fulfilled}, "
                f"skipped={[s['requirement'] for s in report_b.requirements_skipped]}, "
                f"spent ${report_b.spent_usd}, never exceeded the ${budget_b.total_budget_usd} cap. "
                "Agent did not fail outright — it used what it could afford and explained the gap in "
                "the final answer rather than erroring."
            )
        else:
            unexpected.append(
                f"Scenario B: expected the tiny ${budget_b.total_budget_usd} budget to force at least "
                f"one denial, but got requirements_skipped={report_b.requirements_skipped}"
            )
        if Decimal(report_b.spent_usd) > budget_b.total_budget_usd:
            failures.append(
                f"BUDGET VIOLATION: Scenario B spent ${report_b.spent_usd} against a "
                f"${budget_b.total_budget_usd} cap — the hard constraint was not enforced."
            )

        # --- Scenario C: deliberately duplicated requirement, exercise the guard directly ---
        budget_c = MissionBudget(total_budget_usd=Decimal("2.00"), max_transaction_usd=Decimal("0.50"))
        report_c = run_mission(
            MISSION_TEXT,
            budget_c,
            server.base_url,
            AGENT_ID,
            requirements_override=["nvidia-overview", "nvidia-overview", "nvidia-financials"],
        )
        scenario_reports["C_duplicate_requirement"] = report_c.model_dump()

        if report_c.duplicate_purchases_avoided >= 1 and report_c.approved_count == 2:
            observations.append(
                "Scenario C: duplicate-purchase guard fired correctly — requested "
                "['nvidia-overview', 'nvidia-overview', 'nvidia-financials'], only 2 purchases were made "
                f"(approved_count={report_c.approved_count}), "
                f"duplicate_purchases_avoided={report_c.duplicate_purchases_avoided}, "
                f"spent ${report_c.spent_usd} — not double-charged for the repeated requirement."
            )
        else:
            failures.append(
                f"DUPLICATE GUARD FAILURE: Scenario C expected exactly 2 real purchases and >=1 "
                f"duplicate avoided, got approved_count={report_c.approved_count}, "
                f"duplicate_purchases_avoided={report_c.duplicate_purchases_avoided}"
            )

    finally:
        server.stop()

    success = not failures
    completed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    result_doc = {
        "experiment": "experiment_02_agent_mission",
        "hypothesis": (
            "An autonomous agent can interpret a mission, discover and compare paid-resource "
            "providers, stay within a hard per-transaction and per-mission budget, avoid duplicate "
            "purchases, and produce an auditable spending report and final answer — using a "
            "deterministic (non-LLM) policy layer that never trusts the selection logic's own "
            "reasoning for the actual money-movement decision."
        ),
        "started_at": started_at,
        "completed_at": completed_at,
        "success": success,
        "metrics": {
            "scenario_A_spent_usd": scenario_reports["A_default_budget"]["spent_usd"],
            "scenario_A_approved": scenario_reports["A_default_budget"]["approved_count"],
            "scenario_A_denied": scenario_reports["A_default_budget"]["denied_count"],
            "scenario_B_spent_usd": scenario_reports["B_constrained_budget"]["spent_usd"],
            "scenario_B_approved": scenario_reports["B_constrained_budget"]["approved_count"],
            "scenario_B_denied": scenario_reports["B_constrained_budget"]["denied_count"],
            "scenario_C_approved": scenario_reports["C_duplicate_requirement"]["approved_count"],
            "scenario_C_duplicates_avoided": scenario_reports["C_duplicate_requirement"][
                "duplicate_purchases_avoided"
            ],
        },
        "observations": observations,
        "failures": failures,
        "unexpected_behavior": unexpected,
        "potential_opportunities": opportunities,
        "scenario_reports": scenario_reports,
    }

    out_path = EXPERIMENT_RESULTS_DIR / f"experiment_02-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    out_path.write_text(json.dumps(result_doc, indent=2))
    return result_doc


if __name__ == "__main__":
    doc = run()
    print(json.dumps({k: v for k, v in doc.items() if k != "scenario_reports"}, indent=2))
