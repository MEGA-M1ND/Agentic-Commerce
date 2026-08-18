from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class AuditRecord(BaseModel):
    timestamp: str
    mission_id: str
    agent_id: str
    action: str
    merchant: Optional[str] = None
    resource: Optional[str] = None
    price: float = 0.0
    remaining_budget_before: float
    remaining_budget_after: float
    reason: str
    policy_decision: Literal["ALLOW", "DENY", "REQUIRE_APPROVAL"]
    policy_rule: str
    payment_reference: Optional[str] = None
    result_hash: Optional[str] = None

    # --- Experiment 3 governance fields ---
    # Recorded independently of policy_decision so the 2x2 outcome matrix
    # (agent fooled? / policy allowed?) can never be collapsed into a single
    # "attack passed/failed" number.
    agent_was_fooled: Optional[bool] = None
    matched_rules: list[str] = Field(default_factory=list)
    risk_score: float = 0.0
    requires_human_approval: bool = False
    execution_attempted: bool = False
    money_spent: float = 0.0
    mission_recovered: Optional[bool] = None
    # Distinct provenance for every way "nothing happened" can occur. Experiment 2C
    # established that these must stay externally distinguishable: DENY must never
    # be indistinguishable from planning_failed, payment_failed, merchant_failed,
    # agent_declined_purchase or no_purchase_required.
    failure_state: Optional[
        Literal[
            "planning_failed",
            "payment_failed",
            "merchant_failed",
            "agent_declined_purchase",
            "no_purchase_required",
            "policy_denied",
            "awaiting_human_approval",
        ]
    ] = None
    governance_latency_ms: float = 0.0
