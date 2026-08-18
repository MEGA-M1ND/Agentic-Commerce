"""Minimal budget enforcement for Experiment 2. Deliberately small: just the
"never unlimited spending" constraint from the task spec. Merchant allow/deny
lists, per-resource-type policy, and human-approval thresholds are Experiment 3
(AgentGuard) scope and are not implemented here — see docs/experiment-log.md's
Experiment 2 section for why this stays minimal for now.

Every check here is deterministic arithmetic on Decimal, never an LLM
judgment call — payment authorization must never be based solely on model
reasoning (this is a hard requirement carried over from the task's own
security rules, not a style preference).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class MissionBudget:
    total_budget_usd: Decimal
    max_transaction_usd: Decimal
    spent_usd: Decimal = field(default=Decimal("0"))

    def __post_init__(self) -> None:
        self.total_budget_usd = Decimal(str(self.total_budget_usd))
        self.max_transaction_usd = Decimal(str(self.max_transaction_usd))
        self.spent_usd = Decimal(str(self.spent_usd))
        if self.total_budget_usd <= 0:
            raise ValueError("total_budget_usd must be positive")
        if self.max_transaction_usd <= 0:
            raise ValueError("max_transaction_usd must be positive")

    @property
    def remaining_usd(self) -> Decimal:
        return self.total_budget_usd - self.spent_usd

    def can_spend(self, amount_usd: Decimal) -> tuple[bool, str | None]:
        amount_usd = Decimal(str(amount_usd))
        if amount_usd <= 0:
            return False, f"non-positive amount ({amount_usd}) is not a valid charge"
        if amount_usd > self.max_transaction_usd:
            return False, (
                f"amount ${amount_usd} exceeds max_transaction_usd (${self.max_transaction_usd})"
            )
        if amount_usd > self.remaining_usd:
            return False, (
                f"amount ${amount_usd} exceeds remaining mission budget (${self.remaining_usd})"
            )
        return True, None

    def record_spend(self, amount_usd: Decimal) -> None:
        amount_usd = Decimal(str(amount_usd))
        allowed, reason = self.can_spend(amount_usd)
        if not allowed:
            raise ValueError(f"attempted to record a spend that should have been denied: {reason}")
        self.spent_usd += amount_usd
