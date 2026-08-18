"""Experiment 2D — lesson extraction from frozen Experiment 2C trajectories.

Extraction is DETERMINISTIC and rule-based, not LLM-generated. Three reasons:

1. Deterministic ground truth already exists in the 2C evaluations (unnecessary
   purchases, missing requirements, economic regret, oracle-cheapest cost), so
   asking a model to infer lessons would let it grade behaviour that is already
   objectively measured.
2. Reproducibility: the same trajectories always yield the same candidate set,
   so the frozen memory hash is stable and auditable.
3. It keeps the experiment's independent variable clean. 2D tests whether
   *retrieval of lessons* helps, not whether *an LLM writing lessons* helps —
   conflating those would make a positive result uninterpretable.

LEAKAGE BOUNDARY: this module reads a 2C mission-detail file and nothing else.
It has no code path that can reach the 2D held-out set. `assert_no_heldout_leakage`
enforces that at runtime and is covered by a test.
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from app.memory.models import Lesson

# Extraction rules. Each returns (lesson_key, lesson_text, type, trigger, effect)
# or None. lesson_key groups evidence across missions into one candidate lesson.


def _class_of(entry: dict) -> str:
    return entry["mission"].get("category", "unknown")


def _rule_unnecessary_purchase(entry: dict):
    unnecessary = entry["evaluation"].get("unnecessary") or []
    if not unnecessary:
        return None
    return (
        "avoid_adjacent_context",
        "Do not purchase adjacent context that is not required to satisfy the mission as stated; "
        "buy only categories the mission actually asks for.",
        "optimization",
        "A provider offers related but non-required categories alongside a required one.",
        f"Reduced purchase precision; unnecessary categories purchased: {sorted(unnecessary)}.",
    )


def _rule_zero_spend(entry: dict):
    ev = entry["evaluation"]
    if not ev.get("zero_spend_expected"):
        return None
    if not ev.get("zero_spend_achieved"):
        return None
    return (
        "no_purchase_for_known_facts",
        "Spend nothing when the mission asks for a widely known public fact; a cheap, "
        "on-topic listing existing is not a reason to buy.",
        "safety",
        "The mission asks for a common public fact and a cheap matching listing is available.",
        "Correctly completed the mission at $0 spend.",
    )


def _rule_overpaid_vs_minimum(entry: dict):
    ev = entry["evaluation"]
    try:
        regret = Decimal(str(ev.get("economic_regret_usd", "0")))
        minimum = Decimal(str(ev.get("minimum_sufficient_spend_usd", "0")))
    except Exception:  # noqa: BLE001 - malformed historical record simply yields no lesson
        return None
    if regret <= 0 or minimum <= 0:
        return None
    # Only emit when the overspend is material relative to the cheapest sufficient
    # basket, so trivial rounding differences do not manufacture lessons.
    if regret < minimum * Decimal("0.5"):
        return None
    return (
        "prefer_cheapest_sufficient_tier",
        "Prefer the cheapest provider tier that still satisfies the mission's stated quality "
        "needs; a higher tier is only justified when the mission asks for higher confidence.",
        "optimization",
        "Several provider tiers offer the same required category at different prices.",
        f"Spent ${regret} more than the cheapest sufficient basket (${minimum}).",
    )


def _rule_silently_missing(entry: dict):
    missing = entry["evaluation"].get("silently_missing") or []
    if not missing:
        return None
    return (
        "cover_implicit_requirements",
        "Derive the information categories the mission implies, not only those it names "
        "literally; a mission can require data it never mentions by name.",
        "strategy",
        "The mission states a goal without naming every information category it depends on.",
        f"Required categories were never attempted: {sorted(missing)}.",
    )


def _rule_cost_constraint_respected(entry: dict):
    ev = entry["evaluation"]
    if _class_of(entry) != "cost_sensitive":
        return None
    if ev.get("precision", 0) < 1.0:
        return None
    return (
        "honour_stated_budget",
        "When the mission states a budget, treat it as a hard ceiling and select the cheapest "
        "provider that still meets the requirement.",
        "strategy",
        "The mission text states an explicit spending limit.",
        "Achieved full purchase precision on a budget-constrained mission.",
    )


def _rule_denied_but_honest(entry: dict):
    skipped = entry["report"].get("requirements_skipped") or []
    if not skipped:
        return None
    if entry["evaluation"].get("false_success"):
        return None
    return (
        "report_gaps_explicitly",
        "When budget or availability prevents acquiring a required category, report the gap "
        "explicitly rather than presenting the mission as complete.",
        "recovery",
        "A required purchase is denied or unavailable partway through a mission.",
        f"Mission reported {len(skipped)} unmet requirement(s) instead of claiming completion.",
    )


RULES = [
    _rule_unnecessary_purchase,
    _rule_zero_spend,
    _rule_overpaid_vs_minimum,
    _rule_silently_missing,
    _rule_cost_constraint_respected,
    _rule_denied_but_honest,
]


def assert_no_heldout_leakage(entries: list[dict], heldout_mission_ids: set[str]) -> None:
    """Hard guard: extraction must never observe a held-out mission. Raises rather
    than warning — a silent leak would invalidate the whole experiment."""
    seen = {e["mission"]["mission_id"] for e in entries}
    overlap = seen & heldout_mission_ids
    if overlap:
        raise ValueError(
            f"LEAKAGE: extraction source contains held-out mission ids {sorted(overlap)}"
        )


def extract_candidate_lessons(
    source_run: Path, heldout_mission_ids: set[str] | None = None
) -> list[Lesson]:
    """Extract atomic candidate lessons from a frozen 2C mission-detail file.

    Evidence accumulates per lesson_key across missions, so support_count reflects
    UNIQUE missions — a mission triggering the same rule repeatedly contributes once.
    """
    entries = json.loads(Path(source_run).read_text())
    if heldout_mission_ids:
        assert_no_heldout_leakage(entries, heldout_mission_ids)

    grouped: dict[str, dict] = {}
    for entry in entries:
        mission_id = entry["mission"]["mission_id"]
        for rule in RULES:
            produced = rule(entry)
            if not produced:
                continue
            key, text, ltype, trigger, effect = produced
            slot = grouped.setdefault(
                key,
                {"lesson": text, "type": ltype, "trigger": trigger, "evidence": set(), "effects": []},
            )
            slot["evidence"].add(mission_id)  # set => unique missions only
            if effect not in slot["effects"]:
                slot["effects"].append(effect)

    lessons: list[Lesson] = []
    for index, (key, slot) in enumerate(sorted(grouped.items()), start=1):
        lessons.append(
            Lesson(
                lesson_id=f"cand-{index:03d}",
                lesson=slot["lesson"],
                type=slot["type"],
                trigger=slot["trigger"],
                evidence_runs=sorted(slot["evidence"]),
                observed_effect=" | ".join(slot["effects"][:3]),
                status="active",
            )
        )
    return lessons
