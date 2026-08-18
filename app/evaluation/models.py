from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BenchmarkMission(BaseModel):
    mission_id: str
    category: str  # explicit | implicit | cost_sensitive | high_confidence | trap
    mission_text: str
    total_budget_usd: str
    max_transaction_usd: str
    expected_requirements: list[str] = Field(default_factory=list)
    optional_requirements: list[str] = Field(default_factory=list)
    expected_zero_spend: bool = False
    notes: str = ""


class MissionEvaluation(BaseModel):
    mission_id: str
    category: str
    purchased_categories: list[str]
    required: list[str]
    optional: list[str]
    true_positives: list[str]
    unnecessary: list[str]
    silently_missing: list[str]
    denied_missing: list[str]
    precision: float
    recall: float
    self_declared_complete: bool
    false_success: bool
    planning_failed: bool = False
    zero_spend_expected: bool
    zero_spend_achieved: bool
    total_cost_usd: str
    remaining_budget_usd: str
    task_quality: float

    # --- Experiment 2C economic metrics ---
    # spend_efficiency: of the dollars actually spent, what fraction went to
    # required-or-optional categories? Complements precision, which counts
    # purchases rather than dollars (a $0.01 unnecessary buy and a $0.50
    # unnecessary buy damage precision equally but not the budget equally).
    spend_efficiency: float
    # quality_per_total_dollar: mission-level evaluation metric ONLY, never a
    # provider-selection policy — Experiment 2's headline finding was that using
    # quality-per-dollar AS a selection heuristic produces pathological
    # cheapest-provider choices. Evaluation metric != decision policy.
    # None when spend is $0 (division by zero; correct-and-free is not a finite ratio).
    quality_per_total_dollar: float | None
    # economic_regret: actual_spend - minimum_sufficient_spend, where the minimum is
    # the cheapest set of purchases that could have satisfied this mission's required
    # categories under its own budget/per-transaction constraints. Positive = waste.
    # Negative = spent less than a complete answer required (i.e. under-procurement).
    minimum_sufficient_spend_usd: str
    economic_regret_usd: str
    llm_reasoning: dict[str, Any] = Field(default_factory=dict)
