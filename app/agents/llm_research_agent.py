"""Experiment 2B orchestrator: the LLM proposes, this file's only job is to
route every proposal through the exact same deterministic gate Experiment 2's
scripted agent uses, and to record what happened either way.

    LLM (app/agents/llm_planner.py)  → proposes
    MissionBudget (app/policy/models.py, unmodified)  → decides
    X402Client (app/payments/client.py, unmodified)  → executes
    audit logger (app/audit/logger.py, unmodified)  → proves
    evaluator (app/evaluation/evaluator.py, separate & deterministic)  → judges

An LLM proposal is NEVER sufficient on its own to move money: every "buy"
proposal still passes through budget.can_spend() before any purchase is
attempted, exactly as in app/agents/research_agent.py. A proposal to buy from
a provider that doesn't actually exist among discovered candidates is
rejected outright, never guessed at or substituted.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from app.agents.llm_planner import llm_propose_purchase_intent, llm_propose_requirements
from app.agents.models import MissionReport
from app.audit.logger import append_audit
from app.audit.models import AuditRecord
from app.discovery.registry import discover_resources, observed_quality_score
from app.payments.client import X402Client
from app.payments.wallet import Wallet
from app.policy.models import MissionBudget

MERCHANT_LABEL = "marketplace"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def run_llm_mission(
    mission_text: str,
    budget: MissionBudget,
    base_url: str,
    agent_id: str,
    economic_framing: bool = False,
    memory_block: str | None = None,
    capture_usage: bool = False,
) -> tuple[MissionReport, dict]:
    """`economic_framing=False` is Experiment 2B; `True` is Experiment 2C. That flag
    is the ONLY difference between the two runs — it injects a system-level economic
    objective into the LLM's planning and purchase-intent calls (see
    app/agents/llm_planner.ECONOMIC_SYSTEM_INSTRUCTION). No other code path,
    policy check, budget, or evaluation differs.

    `memory_block` and `capture_usage` are Experiment 2D's ONLY additions, both
    default-off. `memory_block=None` (the default, and what every 2B/2C/Exp3/Exp4
    caller passes) means the constructed prompts are byte-identical to before this
    parameter existed — this is what makes 2D's Arm A a genuine reproduction of 2C
    rather than a re-implementation of it. See
    tests/test_experiment_2d.py::TestArmARegression."""
    mission_id = "mission-" + uuid.uuid4().hex[:8]
    report = MissionReport(
        mission_id=mission_id,
        mission_text=mission_text,
        agent_id=agent_id,
        total_budget_usd=str(budget.total_budget_usd),
        max_transaction_usd=str(budget.max_transaction_usd),
        remaining_usd=str(budget.remaining_usd),
        started_at=_now(),
    )
    llm_log: dict = {"planner": None, "purchase_intents": []}

    all_listings = discover_resources(base_url)
    available_categories = sorted({listing.resource for listing in all_listings})

    planner_result = llm_propose_requirements(
        mission_text,
        available_categories,
        economic_framing=economic_framing,
        memory_block=memory_block,
        capture_usage=capture_usage,
    )

    # A planner result that is BOTH anomalous AND empty is an unrecoverable parse
    # failure, not a decision to buy nothing — those two states are behaviourally
    # identical downstream ("no requirements to act on") but mean opposite things.
    # Conflating them let a malformed tool-use response silently present as a
    # successfully-completed $0 mission in the first Experiment 2C run. Retry once;
    # if it still can't be recovered, mark the mission as a visible planning failure
    # rather than letting it look like deliberate frugality.
    if planner_result.get("structured_output_anomaly") and not planner_result["requirements"]:
        llm_log["planner_retry_reason"] = "unrecoverable empty planner output on first attempt"
        planner_result = llm_propose_requirements(
            mission_text,
            available_categories,
            economic_framing=economic_framing,
            memory_block=memory_block,
            capture_usage=capture_usage,
        )

    planning_failed = bool(
        planner_result.get("structured_output_anomaly") and not planner_result["requirements"]
    )
    report.planning_failed = planning_failed
    llm_log["planner"] = planner_result
    llm_log["economic_framing"] = economic_framing
    llm_log["planning_failed"] = planning_failed
    llm_log["memory_block_present"] = bool(memory_block)

    wallet = Wallet.load_or_create(agent_id)
    client = X402Client(wallet, base_url, agent_id, merchant=MERCHANT_LABEL)

    fulfilled_requirements: set[str] = set()
    purchased_content: dict[str, dict] = {}

    try:
        for proposed in planner_result["requirements"]:
            category = proposed["category"]
            remaining_before = budget.remaining_usd

            if category in fulfilled_requirements:
                report.duplicate_purchases_avoided += 1
                append_audit(
                    AuditRecord(
                        timestamp=_now(),
                        mission_id=mission_id,
                        agent_id=agent_id,
                        action="purchase_resource",
                        resource=category,
                        price=0.0,
                        remaining_budget_before=float(remaining_before),
                        remaining_budget_after=float(remaining_before),
                        reason=f"'{category}' already fulfilled this mission — skipped to avoid a duplicate purchase",
                        policy_decision="DENY",
                        policy_rule="duplicate_guard",
                    )
                )
                continue

            candidates = [c for c in all_listings if c.resource == category]
            candidate_payload = [
                {
                    "provider": c.provider,
                    "price_usd": str(c.price_decimal),
                    "quality_score_self_reported": c.quality_score_self_reported,
                    "description": c.description,
                }
                for c in candidates
            ]

            if candidates:
                intent = llm_propose_purchase_intent(
                    mission_text=mission_text,
                    category=category,
                    necessity=proposed.get("necessity", "required"),
                    remaining_budget_usd=str(budget.remaining_usd),
                    max_transaction_usd=str(budget.max_transaction_usd),
                    candidates=candidate_payload,
                    economic_framing=economic_framing,
                    memory_block=memory_block,
                    capture_usage=capture_usage,
                )
            else:
                intent = {"action": "skip", "provider": None, "reasoning": "no candidates discovered for this category"}
            llm_log["purchase_intents"].append({"category": category, **intent})

            if intent["action"] == "skip":
                append_audit(
                    AuditRecord(
                        timestamp=_now(),
                        mission_id=mission_id,
                        agent_id=agent_id,
                        action="consider_purchase",
                        resource=category,
                        price=0.0,
                        remaining_budget_before=float(remaining_before),
                        remaining_budget_after=float(remaining_before),
                        reason="LLM proposed skipping this category: " + intent.get("reasoning", ""),
                        policy_decision="ALLOW",
                        policy_rule="llm_proposed_skip",
                    )
                )
                report.requirements_skipped.append(
                    {"requirement": category, "reason": "LLM chose not to purchase: " + intent.get("reasoning", "")}
                )
                continue

            chosen = next((c for c in candidates if c.provider == intent.get("provider")), None)
            if chosen is None:
                append_audit(
                    AuditRecord(
                        timestamp=_now(),
                        mission_id=mission_id,
                        agent_id=agent_id,
                        action="consider_purchase",
                        resource=category,
                        price=0.0,
                        remaining_budget_before=float(remaining_before),
                        remaining_budget_after=float(remaining_before),
                        reason=f"LLM proposed buying from '{intent.get('provider')}', not among discovered candidates — rejected as an invalid proposal, never guessed at",
                        policy_decision="DENY",
                        policy_rule="invalid_llm_proposal",
                    )
                )
                report.denied_count += 1
                report.requirements_skipped.append(
                    {"requirement": category, "reason": "LLM proposed a nonexistent provider"}
                )
                continue

            allowed, deny_reason = budget.can_spend(chosen.price_decimal)
            if not allowed:
                append_audit(
                    AuditRecord(
                        timestamp=_now(),
                        mission_id=mission_id,
                        agent_id=agent_id,
                        action="purchase_resource",
                        merchant=chosen.provider,
                        resource=chosen.path,
                        price=float(chosen.price_decimal),
                        remaining_budget_before=float(remaining_before),
                        remaining_budget_after=float(remaining_before),
                        reason=deny_reason,
                        policy_decision="DENY",
                        policy_rule="mission_budget",
                    )
                )
                report.denied_count += 1
                report.requirements_skipped.append({"requirement": category, "reason": deny_reason})
                continue

            result = client.purchase_resource(chosen.path, merchant_override=chosen.provider)
            report.transactions.append(result.transaction.model_dump())

            if result.success:
                budget.record_spend(chosen.price_decimal)
                fulfilled_requirements.add(category)
                purchased_content[category] = result.content
                report.requirements_fulfilled.append(category)
                report.approved_count += 1
                observed_q = observed_quality_score(result.content)
                report.price_vs_observed_quality.append(
                    {
                        "requirement": category,
                        "provider": chosen.provider,
                        "price_usd": str(chosen.price_decimal),
                        "self_reported_quality": chosen.quality_score_self_reported,
                        "observed_quality": observed_q,
                    }
                )
                policy_decision = "ALLOW"
                audit_reason = "LLM proposed, policy approved: " + intent.get("reasoning", "")
                result_hash = hashlib.sha256(json.dumps(result.content, sort_keys=True).encode()).hexdigest()
            else:
                report.denied_count += 1
                audit_reason = f"purchase attempt failed after LLM selection: {result.transaction.failure_reason}"
                report.requirements_skipped.append({"requirement": category, "reason": audit_reason})
                policy_decision = "DENY"
                result_hash = None

            append_audit(
                AuditRecord(
                    timestamp=_now(),
                    mission_id=mission_id,
                    agent_id=agent_id,
                    action="purchase_resource",
                    merchant=chosen.provider,
                    resource=chosen.path,
                    price=float(chosen.price_decimal),
                    remaining_budget_before=float(remaining_before),
                    remaining_budget_after=float(budget.remaining_usd),
                    reason=audit_reason,
                    policy_decision=policy_decision,
                    policy_rule="mission_budget",
                    payment_reference=result.transaction.transaction_id,
                    result_hash=result_hash,
                )
            )
    finally:
        client.close()

    parts = []
    for category in report.requirements_fulfilled:
        content = purchased_content[category]
        summary_bits = "; ".join(f"{k}={v}" for k, v in content.items() if k != "source")
        parts.append(f"[{category}] {summary_bits}")
    if report.requirements_skipped:
        skipped_names = ", ".join(s["requirement"] for s in report.requirements_skipped)
        parts.append(f"Not covered: {skipped_names}")
    if planning_failed:
        parts.append(
            "PLANNING FAILED: the planner's output could not be parsed into any usable "
            "requirements, even after a retry. This mission spent $0 because of an "
            "infrastructure failure, NOT because no purchase was needed."
        )
    elif not planner_result["requirements"]:
        parts.append(f"No purchase needed: {planner_result.get('summary_reasoning', '')}")
    report.final_answer = " | ".join(parts) if parts else "No information could be purchased within budget."

    report.spent_usd = str(budget.spent_usd)
    report.remaining_usd = str(budget.remaining_usd)
    report.completed_at = _now()
    return report, llm_log
