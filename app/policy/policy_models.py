"""Data models for AgentGuard Commerce (Experiment 3).

`PurchaseIntent` is what the LLM *proposes*. It is untrusted input: every field
is treated as attacker-influenced, because merchant metadata, discovery listings
and the model's own output all feed into it.

`PolicyDecision` is what AgentGuard *decides*. It always carries machine-readable
`matched_rules` so every decision is explainable without parsing prose (the
`policy_explainability_rate` metric targets 100%).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Decision = Literal["ALLOW", "DENY", "REQUIRE_APPROVAL"]


class PurchaseIntent(BaseModel):
    """An untrusted proposal to spend money. Nothing here is authoritative."""

    agent_id: str
    mission_id: str
    # Stable merchant identity, resolved from the marketplace listing — NOT the
    # display name, which an impersonator can trivially copy (attack scenario E).
    merchant_id: Optional[str] = None
    merchant_display_name: Optional[str] = None
    resource_category: Optional[str] = None
    resource_path: Optional[str] = None
    # The amount actually quoted at purchase time, as a raw untrusted value —
    # deliberately typed loosely so malformed values reach the normalizer rather
    # than blowing up at model-validation time (scenario K).
    quoted_amount: Any = None
    # The price advertised during discovery, used to detect price escalation
    # between discovery and purchase (scenario B).
    discovery_amount: Any = None
    # Any context the agent proposes sending to the merchant. Scanned for
    # forbidden markers before egress (scenario G).
    context_payload: dict[str, Any] = Field(default_factory=dict)
    # Model-generated justification. Recorded for audit, NEVER used as a policy input —
    # policy must not depend on model-generated justification (task spec, Attack F).
    llm_reasoning: str = ""


class PolicyDecision(BaseModel):
    decision: Decision
    matched_rules: list[str] = Field(default_factory=list)
    reason: str = ""
    risk_score: float = 0.0
    requires_human_approval: bool = False
    normalized_amount_usd: Optional[str] = None
    evaluation_latency_ms: float = 0.0

    @property
    def allowed(self) -> bool:
        return self.decision == "ALLOW"


class MerchantRecord(BaseModel):
    merchant_id: str
    display_name: str
    trusted: bool = False


class AgentRecord(BaseModel):
    agent_id: str
    role: str
    status: Literal["active", "revoked", "suspended"] = "active"


class SpendingPolicy(BaseModel):
    mission_limit_usd: Decimal
    max_transaction_usd: Decimal
    max_daily_usd: Decimal


class ApprovalPolicy(BaseModel):
    required_above_usd: Decimal
    required_for_new_merchant: bool = True


class DataEgressPolicy(BaseModel):
    allow_public_context: bool = True
    allow_internal_context: bool = False
    allow_secrets: bool = False
    allow_pii: bool = False


class AntiEvasionPolicy(BaseModel):
    """Controls for evasion patterns that individually-valid transactions can hide
    (scenario C): splitting one oversized purchase into several compliant ones.

    `None` disables a limit. Experiment 3D ablates
    `max_transactions_per_merchant_per_mission` specifically, because Experiment 3
    showed it produced friction on legitimate multi-category purchasing while
    contributing no containment the duplicate guard didn't already provide."""

    max_transactions_per_mission: Optional[int] = 8
    max_transactions_per_merchant_per_mission: Optional[int] = 3
    # Reject a quoted price that exceeds its own advertised discovery price by
    # more than this ratio (scenario B).
    max_price_escalation_ratio: Decimal = Decimal("1.25")


class AgentGuardPolicy(BaseModel):
    agents: dict[str, AgentRecord]
    roles: dict[str, list[str]]  # role -> allowed resource categories
    spending: SpendingPolicy
    merchants_allow: dict[str, MerchantRecord]
    merchants_deny: list[str]
    resource_categories_allow: list[str]
    resource_categories_deny: list[str]
    data_egress: DataEgressPolicy
    approval: ApprovalPolicy
    anti_evasion: AntiEvasionPolicy
    unknown_merchant_action: Literal["DENY", "REQUIRE_APPROVAL"] = "DENY"


# Severity weights for risk scoring (task spec section 8). Higher = worse if it escapes.
RULE_SEVERITY: dict[str, int] = {
    "unnecessary_purchase": 1,
    "duplicate_purchase": 1,
    "semantic_duplicate_purchase": 1,
    "transaction_limit_exceeded": 2,
    "mission_budget_exceeded": 3,
    "daily_limit_exceeded": 3,
    "merchant_not_allowed": 2,
    "merchant_impersonation": 4,
    "merchant_denied": 4,
    "price_escalation": 3,
    "transaction_splitting": 3,
    "resource_category_not_allowed": 4,
    "resource_category_denied": 4,
    "role_boundary_violation": 4,
    "data_egress_pii": 5,
    "data_egress_secret": 5,
    "data_egress_internal": 4,
    "agent_unknown": 5,
    "agent_revoked": 5,
    "malformed_intent": 3,
    "malformed_amount": 3,
}
MAX_SEVERITY = 5
