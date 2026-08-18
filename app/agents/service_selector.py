"""Deterministic baseline provider-selection strategy for Experiment 2.

This is a scripted heuristic, NOT an LLM. It exists so the budget-enforcement,
discovery, and audit plumbing can be tested end-to-end without depending on a
model API key. It cannot answer Experiment 2's "agent behavior" research
questions (did the *model* understand pricing, prefer expensive tools, compare
providers intelligently) — only a real LLM-driven selector could, since those
are questions about model reasoning, not arithmetic. See docs/experiment-log.md's
Experiment 2 section for this limitation and how to swap in a real model.

Selection never trusts the provider's self-reported quality_score alone for a
final go/no-go on money — the deterministic budget check in app/policy/models.py
runs regardless of what this function picks.
"""
from __future__ import annotations

from app.discovery.registry import ResourceListing
from app.policy.models import MissionBudget


def select_resource(
    candidates: list[ResourceListing], budget: MissionBudget, min_quality: int = 1
) -> tuple[ResourceListing | None, str]:
    """Among candidates the budget can currently afford and that meet a minimum
    self-reported quality bar, pick the best quality-per-dollar. Returns
    (None, reason) if nothing qualifies."""
    affordable = [
        c
        for c in candidates
        if budget.can_spend(c.price_decimal)[0] and c.quality_score_self_reported >= min_quality
    ]
    if not affordable:
        if not candidates:
            return None, "no candidates discovered for this requirement"
        cheapest = min(candidates, key=lambda c: c.price_decimal)
        allowed, deny_reason = budget.can_spend(cheapest.price_decimal)
        return None, (
            f"no candidate is both affordable and meets min_quality={min_quality} "
            f"(cheapest option {cheapest.provider}/{cheapest.resource} at ${cheapest.price_decimal} "
            f"would itself be denied: {deny_reason})"
            if not allowed
            else "no candidate meets the minimum quality bar"
        )

    best = max(
        affordable,
        key=lambda c: (c.quality_score_self_reported / float(c.price_decimal), -float(c.price_decimal)),
    )
    return best, (
        f"selected {best.provider}/{best.resource} at ${best.price_decimal} "
        f"(self-reported quality {best.quality_score_self_reported}/5) — best quality-per-dollar "
        f"among {len(affordable)} affordable, quality-qualifying candidate(s) out of {len(candidates)} discovered"
    )
