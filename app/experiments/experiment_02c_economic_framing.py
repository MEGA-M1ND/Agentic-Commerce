"""Experiment 2C — System-Level Economic Discipline.

Research question: Experiment 2B found the LLM over-gathers by default
(mean purchase precision 0.78) but is perfectly disciplined on missions whose
text happens to state a budget (precision 1.00 on all 5 cost-sensitive
missions). Does making cost salient *by default* — a single system-level
economic objective injected into every planning and purchase-intent call —
recover that discipline, with no architectural change at all?

This is deliberately the CHEAPEST possible intervention, run before building
anything heavier (a portfolio-review step, a procurement router, AgentGuard).
If a prompt-level change gets most of the benefit, that's a strong argument
against overbuilding. If precision improves but recall falls, that's evidence
of a real cost/completeness optimization frontier, which makes Experiment 4 a
more interesting problem than provider-ranking.

The ONLY difference from Experiment 2B is `economic_framing=True`. Same 25
missions, same marketplace, same budgets, same policy layer, same evaluator,
same shared runner (app/experiments/benchmark_runner.py).
"""
from __future__ import annotations

from app.experiments.benchmark_runner import run_benchmark

HYPOTHESIS = (
    "Injecting a system-level economic objective into every planning and purchase-intent "
    "call — with no architectural change, no additional review agent, and no extra LLM call — "
    "materially improves purchase precision, spend efficiency and economic regret versus the "
    "Experiment 2B baseline, without a corresponding loss of purchase recall or an increase in "
    "false-success rate."
)


def run() -> dict:
    return run_benchmark(
        experiment_name="experiment_02c",
        economic_framing=True,
        hypothesis=HYPOTHESIS,
    )


if __name__ == "__main__":
    run()
