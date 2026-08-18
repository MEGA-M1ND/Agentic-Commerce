"""Mission -> information-requirements interpretation.

Deliberately simple keyword matching, not NLU or an LLM call — this is a
placeholder for the "interpret the mission" step in the task spec, scoped
down so Experiment 2's budget/discovery/audit plumbing can be tested without
a model API key. It cannot answer "did the model understand the mission
correctly" (there's no model here) — see docs/experiment-log.md.
"""
from __future__ import annotations

DEFAULT_REQUIREMENTS = ["nvidia-overview", "nvidia-financials"]


def interpret_mission(mission_text: str) -> list[str]:
    text = mission_text.lower()
    requirements: list[str] = []
    if "compan" in text or "overview" in text or "nvidia" in text:
        requirements.append("nvidia-overview")
    if "financ" in text or "revenue" in text or "earnings" in text:
        requirements.append("nvidia-financials")
    return requirements or list(DEFAULT_REQUIREMENTS)
