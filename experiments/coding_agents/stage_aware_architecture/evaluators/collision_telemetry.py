"""Track 2 Phase 2H, Task 6 — non-scoring collision telemetry.

Answers "did the agent touch a file the hidden test_patch also touches" as
a structured, analyzable record, separate from both evaluators' pass/fail
verdicts. Intended for a LATER analysis pass asking whether particular
architectures (e.g. arms with a review/revision stage) modify test files
more or less often than others -- never itself a scoring signal, and never
a source of hidden-path leakage: `hidden_test_patch_files` is computed here
strictly evaluator-side, from `task.hidden.test_patch`, and this module is
never imported by any agent-prompt-construction code (agents/coder.py,
agents/planner.py, agents/reviewer.py, agents/requirement_analyst.py) --
see tests/test_track2_phase2h.py::TestCollisionTelemetryNeverLeaksToAgents.
"""
from __future__ import annotations

from typing import Optional


def compute_collision_telemetry(
    *,
    agent_changed_files: list[str],
    hidden_test_patch_files: list[str],
    primary_result: Optional[dict] = None,
    collision_safe_result: Optional[dict] = None,
) -> dict:
    """Pure function -- no I/O, no hidden-data access of its own (both file
    lists are supplied by the caller, already computed evaluator-side).
    `primary_result`/`collision_safe_result` are opaque summary dicts the
    caller builds from BenchmarkCompatibleResult/CollisionSafeResult (or
    None if that evaluator wasn't run) -- this function doesn't interpret
    them, only carries them alongside the overlap computation."""
    agent_set = set(agent_changed_files)
    hidden_set = set(hidden_test_patch_files)
    overlap = sorted(agent_set & hidden_set)
    return {
        "agent_changed_files": sorted(agent_changed_files),
        "hidden_test_patch_files": sorted(hidden_test_patch_files),
        "overlap_count": len(overlap),
        "overlapping_files": overlap,
        "test_patch_collision": len(overlap) > 0,
        "primary_result": primary_result,
        "collision_safe_result": collision_safe_result,
    }
