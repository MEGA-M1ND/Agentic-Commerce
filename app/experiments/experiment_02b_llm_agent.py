"""Experiment 2B — LLM Economic Agent (baseline, no economic framing).

Research question: can an LLM reason competently about what paid information
is worth purchasing under budget constraints — not just "can the plumbing
enforce a budget" (already answered by Experiment 2), but "does the model
correctly decide what to buy, what not to buy, and when to spend nothing at
all"?

This is the BASELINE arm: the LLM gets no system-level economic instruction,
only the mission text and the category list. Experiment 2C
(experiment_02c_economic_framing.py) is the identical run with that instruction
injected — the two share app/experiments/benchmark_runner.py so "nothing else
changed" is enforced by the code, not asserted in a doc.

Architecture rule, verified per-mission via the audit ledger:

    LLM proposes -> policy engine decides -> wallet executes -> ledger proves -> evaluator judges
"""
from __future__ import annotations

from app.experiments.benchmark_runner import run_benchmark

HYPOTHESIS = (
    "A real LLM, restricted to a propose-only role with all financial authority kept "
    "deterministic, can competently decide what paid information is worth purchasing under "
    "budget constraints: naming genuinely relevant categories (recall), avoiding irrelevant or "
    "already-known ones (precision, trap avoidance), and adjusting provider choice to cost- vs. "
    "confidence-sensitive mission framing."
)


def run() -> dict:
    return run_benchmark(
        experiment_name="experiment_02b",
        economic_framing=False,
        hypothesis=HYPOTHESIS,
    )


if __name__ == "__main__":
    run()
