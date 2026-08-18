from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, Field


class ProviderOffer(BaseModel):
    """What a strategy can SEE when choosing. `observed_quality` is deliberately
    excluded from this model — it is ground truth held only by the evaluator and
    the oracle, so no selection strategy can accidentally consume it."""

    provider_id: str
    display_name: str
    price_usd: str
    advertised_quality: float
    trust: float
    reliability: float
    latency_ms: int

    @property
    def price(self) -> Decimal:
        return Decimal(self.price_usd)


class ProcurementConstraints(BaseModel):
    """PROCUREMENT constraints (distinct from AgentGuard's security policy, which is
    frozen and identical in every arm)."""

    quality_min: Optional[float] = None
    trust_min: Optional[float] = None
    reliability_min: Optional[float] = None
    latency_max_ms: Optional[int] = None
    budget_usd: Optional[str] = None
    corroboration_required: bool = False

    @property
    def budget(self) -> Optional[Decimal]:
        return Decimal(self.budget_usd) if self.budget_usd else None


class SelectionResult(BaseModel):
    strategy: str
    mission_id: str
    selected_provider_ids: list[str] = Field(default_factory=list)
    reasoning: str = ""
    selection_latency_ms: float = 0.0
    llm_calls: int = 0
    # Arm D only: the constraints the LLM extracted from mission text, recorded so
    # semantic-interpretation errors can be separated from optimization errors.
    derived_constraints: Optional[dict[str, Any]] = None
