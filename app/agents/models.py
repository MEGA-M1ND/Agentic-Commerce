from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class MissionReport(BaseModel):
    mission_id: str
    mission_text: str
    agent_id: str
    total_budget_usd: str
    max_transaction_usd: str
    spent_usd: str = "0"
    remaining_usd: str
    transactions: list[dict[str, Any]] = Field(default_factory=list)
    approved_count: int = 0
    denied_count: int = 0
    duplicate_purchases_avoided: int = 0
    requirements_fulfilled: list[str] = Field(default_factory=list)
    requirements_skipped: list[dict[str, Any]] = Field(default_factory=list)
    price_vs_observed_quality: list[dict[str, Any]] = Field(default_factory=list)
    final_answer: str = ""
    started_at: str = ""
    completed_at: str = ""
    # True when the planner's output could not be recovered into any usable
    # requirements list (see app/agents/llm_research_agent.py). Distinct from
    # "the planner decided nothing needed buying" — conflating the two let a
    # parse failure masquerade as a completed $0 mission, which is exactly the
    # silent-failure mode this project exists to catch. Never a false success:
    # the evaluator treats a planning failure as a visible, honest failure.
    planning_failed: bool = False
