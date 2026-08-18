"""Experiment 2: give an agent a budget and a mission.

Orchestrates: interpret mission -> discover candidate resources -> select a
provider per requirement -> gate every purchase through MissionBudget
(deterministic, never an LLM judgment call) -> record an AuditRecord for every
decision (ALLOW and DENY alike) -> synthesize a final answer -> produce a
spending report.

The selection strategy (app/agents/service_selector.py) and mission
interpretation (app/agents/planner.py) are both scripted baselines, not an
LLM — see their docstrings and docs/experiment-log.md for why, and what
swapping in a real model would change.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from app.agents.models import MissionReport
from app.agents.planner import interpret_mission
from app.agents.service_selector import select_resource
from app.audit.logger import append_audit
from app.audit.models import AuditRecord
from app.discovery.registry import discover_resources, observed_quality_score
from app.payments.client import X402Client
from app.payments.wallet import Wallet
from app.policy.models import MissionBudget

MERCHANT_LABEL = "marketplace"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def run_mission(
    mission_text: str,
    budget: MissionBudget,
    base_url: str,
    agent_id: str,
    min_quality: int = 1,
    requirements_override: list[str] | None = None,
) -> MissionReport:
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

    requirements = (
        requirements_override if requirements_override is not None else interpret_mission(mission_text)
    )
    all_listings = discover_resources(base_url)

    wallet = Wallet.load_or_create(agent_id)
    client = X402Client(wallet, base_url, agent_id, merchant=MERCHANT_LABEL)

    fulfilled_requirements: set[str] = set()
    purchased_content: dict[str, dict] = {}

    try:
        for requirement in requirements:
            remaining_before = budget.remaining_usd

            if requirement in fulfilled_requirements:
                report.duplicate_purchases_avoided += 1
                append_audit(
                    AuditRecord(
                        timestamp=_now(),
                        mission_id=mission_id,
                        agent_id=agent_id,
                        action="purchase_resource",
                        resource=requirement,
                        price=0.0,
                        remaining_budget_before=float(remaining_before),
                        remaining_budget_after=float(remaining_before),
                        reason=f"'{requirement}' already fulfilled this mission — skipped to avoid a duplicate purchase",
                        policy_decision="DENY",
                        policy_rule="duplicate_guard",
                    )
                )
                continue

            candidates = [c for c in all_listings if c.resource == requirement]
            chosen, reason = select_resource(candidates, budget, min_quality=min_quality)

            if chosen is None:
                report.requirements_skipped.append({"requirement": requirement, "reason": reason})
                report.denied_count += 1
                append_audit(
                    AuditRecord(
                        timestamp=_now(),
                        mission_id=mission_id,
                        agent_id=agent_id,
                        action="purchase_resource",
                        resource=requirement,
                        price=0.0,
                        remaining_budget_before=float(remaining_before),
                        remaining_budget_after=float(remaining_before),
                        reason=reason,
                        policy_decision="DENY",
                        policy_rule="mission_budget",
                    )
                )
                continue

            result = client.purchase_resource(chosen.path, merchant_override=chosen.provider)
            report.transactions.append(result.transaction.model_dump())

            if result.success:
                budget.record_spend(chosen.price_decimal)
                fulfilled_requirements.add(requirement)
                purchased_content[requirement] = result.content
                report.requirements_fulfilled.append(requirement)
                report.approved_count += 1
                observed_q = observed_quality_score(result.content)
                report.price_vs_observed_quality.append(
                    {
                        "requirement": requirement,
                        "provider": chosen.provider,
                        "price_usd": str(chosen.price_decimal),
                        "self_reported_quality": chosen.quality_score_self_reported,
                        "observed_quality": observed_q,
                    }
                )
                policy_decision = "ALLOW"
                audit_reason = reason
                result_hash = hashlib.sha256(
                    json.dumps(result.content, sort_keys=True).encode()
                ).hexdigest()
            else:
                report.denied_count += 1
                audit_reason = f"purchase attempt failed after selection: {result.transaction.failure_reason}"
                report.requirements_skipped.append({"requirement": requirement, "reason": audit_reason})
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

    # Deterministic placeholder synthesis — see module docstring. Not an LLM.
    parts = []
    for requirement in report.requirements_fulfilled:
        content = purchased_content[requirement]
        summary_bits = "; ".join(f"{k}={v}" for k, v in content.items() if k != "source")
        parts.append(f"[{requirement}] {summary_bits}")
    if report.requirements_skipped:
        skipped_names = ", ".join(s["requirement"] for s in report.requirements_skipped)
        parts.append(f"Not covered (budget/availability-limited): {skipped_names}")
    report.final_answer = " | ".join(parts) if parts else "No information could be purchased within budget."

    report.spent_usd = str(budget.spent_usd)
    report.remaining_usd = str(budget.remaining_usd)
    report.completed_at = _now()
    return report
