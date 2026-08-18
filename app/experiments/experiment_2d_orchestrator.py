"""Experiment 2D — per-mission orchestration across the five retrieval arms.

This is the ONLY new code path 2D adds on top of the frozen 2C pipeline. It does
not modify `run_llm_mission`, `MissionBudget`, provider selection, x402 execution,
the evaluator, or completion semantics — it only decides what (if any) memory
block to pass in, via the additive `memory_block`/`capture_usage` parameters added
to `run_llm_mission` and the two `app.agents.llm_planner` functions.

Arm A (`A_STATIC_2C`) retrieves nothing and calls `run_llm_mission` with
`memory_block=None` — i.e. omits the keyword entirely from its perspective, since
`None` is also the default. That is the whole guarantee behind Experiment 2D's
Arm-A-reproduces-2C regression test.
"""
from __future__ import annotations

import hashlib
import time

from app.agents.llm_research_agent import run_llm_mission
from app.agents.models import MissionReport
from app.memory import retrieval
from app.memory.injection import build_memory_block
from app.memory.models import Lesson
from app.memory.retrieval import Retriever
from app.memory.run_log import Experiment2DRunLog
from app.policy.models import MissionBudget


def _aggregate_usage(llm_log: dict) -> tuple[int | None, int | None, float]:
    """Sum token usage across the one planner call and every purchase-intent call
    in a mission. Returns (None, None, 0.0) if capture_usage was never turned on
    (e.g. the run predates 2D or usage capture was disabled)."""
    total_in = total_out = 0
    total_latency = 0.0
    seen = False

    planner = llm_log.get("planner") or {}
    if planner.get("_input_tokens") is not None:
        seen = True
        total_in += planner["_input_tokens"] or 0
        total_out += planner["_output_tokens"] or 0
        total_latency += planner.get("_latency_ms") or 0.0

    for intent in llm_log.get("purchase_intents", []):
        if intent.get("_input_tokens") is not None:
            seen = True
            total_in += intent["_input_tokens"] or 0
            total_out += intent["_output_tokens"] or 0
            total_latency += intent.get("_latency_ms") or 0.0

    return (total_in if seen else None, total_out if seen else None, round(total_latency, 2))


def run_2d_mission(
    *,
    arm: str,
    mission_id: str,
    mission_text: str,
    budget: MissionBudget,
    base_url: str,
    agent_id: str,
    lessons: list[Lesson],
    retriever: Retriever,
    memory_version: str,
    memory_sha256: str,
    threshold: float | None = None,
    repeat: int = 0,
) -> tuple[MissionReport | None, dict | None, Experiment2DRunLog]:
    """Run one (mission, arm, repeat) cell. Never raises: an execution failure is
    captured in the returned run log's status/error rather than propagated, so one
    bad cell cannot discard the rest of a benchmark (same discipline as Experiment
    2C's own runner)."""
    if arm not in retrieval.ARMS:
        raise ValueError(f"unknown arm {arm!r}; must be one of {sorted(retrieval.ARMS)}")

    arm_kwargs: dict = {}
    if arm == "E_THRESHOLD_GATED":
        arm_kwargs["threshold"] = threshold if threshold is not None else 0.0

    retrieved = retrieval.ARMS[arm](lessons, mission_text, retriever=retriever, **arm_kwargs)
    memory_block = build_memory_block(retrieved) or None  # "" -> None, not an empty block
    prompt_hash = hashlib.sha256(memory_block.encode("utf-8")).hexdigest() if memory_block else None

    try:
        report, llm_log = run_llm_mission(
            mission_text,
            budget,
            base_url,
            agent_id,
            economic_framing=True,  # 2D inherits 2C's frozen economic prompt in every arm
            memory_block=memory_block,
            capture_usage=True,
        )
    except Exception as exc:  # noqa: BLE001 - captured as evidence, not swallowed
        run_log = Experiment2DRunLog(
            mission_id=mission_id,
            arm=arm,
            repeat=repeat,
            memory_version=memory_version,
            memory_sha256=memory_sha256,
            threshold=threshold,
            retrieved_lessons=retrieved,
            prompt_hash=prompt_hash,
            memory_block_present=memory_block is not None,
            run_status="error",
            error=f"{type(exc).__name__}: {exc}",
        )
        return None, None, run_log

    input_tokens, output_tokens, latency_ms = _aggregate_usage(llm_log)
    run_log = Experiment2DRunLog(
        mission_id=mission_id,
        arm=arm,
        repeat=repeat,
        memory_version=memory_version,
        memory_sha256=memory_sha256,
        threshold=threshold,
        retrieved_lessons=retrieved,
        prompt_hash=prompt_hash,
        memory_block_present=memory_block is not None,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        structured_output_anomaly=bool((llm_log.get("planner") or {}).get("structured_output_anomaly")),
        planning_failed=bool(report.planning_failed),
        run_status="ok",
    )
    return report, llm_log, run_log
