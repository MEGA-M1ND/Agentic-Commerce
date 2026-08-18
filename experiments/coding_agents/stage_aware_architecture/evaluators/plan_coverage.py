"""Track 2 — plan-coverage scoring: does the PLAN cover what it needed to,
independent of whether the final patch was implemented correctly.

Deliberately kept separate from test-execution/resolution scoring: a bad plan
can still accidentally yield a correct patch (rewarded by test_executor, not
here), and a good plan can still be implemented incorrectly (penalized by
test_executor, not here). This module only ever looks at the PLAN artifact.

Two different comparison methods are used deliberately:
  - files and tests are compared by identifier (path / test-id substring
    match) — these are structured identifiers, not natural language, so
    lexical comparison is the CORRECT method here, not a shortcut.
  - actions and constraints are compared by semantic similarity (same
    injectable similarity_fn as requirement_recovery.py) — these are prose,
    where lexical matching would be exactly the weak scoring method the
    requirement-recovery design explicitly rejects.

Phase 2F, Task 6 CORRECTION: PlannerOutput was flattened from 4 fields (3
parallel arrays plus a dict-valued requirement_to_plan_mapping) to ONE
tagged `items` list (FILE | ACTION | TEST | CONSTRAINT). The explicit
requirement-to-step mapping is gone; `plan.files()/tests()/actions()` now
supply what `files_likely_affected`/`tests_required`/`implementation_steps`
did, and CONSTRAINT-tagged items are folded into the same action-matching
text pool used for both required_actions and known_constraints (a
requirement the planner explicitly tagged as a constraint is at least as
strong evidence of coverage as an incidental mention in an action step).
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from experiments.coding_agents.stage_aware_architecture.evaluators.semantic_similarity import (
    similarity as default_similarity,
)
from experiments.coding_agents.stage_aware_architecture.schema import PlanCoverageResult, PlannerOutput

ACTION_MATCH_THRESHOLD = 0.5
CONSTRAINT_MATCH_THRESHOLD = 0.5


def files_touched_by_patch(patch: str) -> list[str]:
    """Extract file paths from a unified diff's `diff --git a/X b/Y` headers."""
    return re.findall(r"^diff --git a/(\S+) b/\S+", patch, flags=re.MULTILINE)


def _file_covered(required_file: str, planned_files: list[str]) -> bool:
    required_basename = required_file.rsplit("/", 1)[-1]
    return any(
        required_file in planned or required_basename in planned or planned in required_file
        for planned in planned_files
    )


def _test_covered(required_test_id: str, planned_tests: list[str]) -> bool:
    # Test identifiers embed a file/module/class component before "::" or
    # " > " (pytest vs. Java conventions) -- match on that component or the
    # full id, never on unrelated substrings.
    key = re.split(r"::| > ", required_test_id)[0]
    return any(key in planned or required_test_id in planned for planned in planned_tests)


def score_plan_coverage(
    plan: PlannerOutput,
    *,
    required_files: list[str],
    required_actions: list[str],
    required_tests: list[str],
    known_constraints: list[str],
    similarity_fn: Optional[Callable[[str, str], float]] = None,
) -> PlanCoverageResult:
    similarity_fn = similarity_fn or default_similarity
    missing: list[str] = []

    if required_files:
        file_hits = [f for f in required_files if _file_covered(f, plan.files())]
        file_score = len(file_hits) / len(required_files)
        missing += [f"file:{f}" for f in required_files if f not in file_hits]
    else:
        file_score = 1.0

    if required_tests:
        test_hits = [t for t in required_tests if _test_covered(t, plan.tests())]
        test_score = len(test_hits) / len(required_tests)
        missing += [f"test:{t}" for t in required_tests if t not in test_hits]
    else:
        test_score = 1.0

    plan_action_text = list(plan.actions()) + list(plan.constraints())
    if required_actions:
        action_hits = 0
        for action in required_actions:
            best = max((similarity_fn(action, step) for step in plan_action_text), default=0.0)
            if best >= ACTION_MATCH_THRESHOLD:
                action_hits += 1
            else:
                missing.append(f"action:{action}")
        action_score = action_hits / len(required_actions)
    else:
        action_score = 1.0

    if known_constraints:
        constraint_hits = 0
        for constraint in known_constraints:
            best = max((similarity_fn(constraint, step) for step in plan_action_text), default=0.0)
            if best >= CONSTRAINT_MATCH_THRESHOLD:
                constraint_hits += 1
            else:
                missing.append(f"constraint:{constraint}")
        constraint_score = constraint_hits / len(known_constraints)
    else:
        constraint_score = 1.0

    coverage_score = round((file_score + test_score + action_score + constraint_score) / 4, 4)

    return PlanCoverageResult(
        covers_required_files=file_score >= 0.5,
        covers_required_actions=action_score >= 0.5,
        covers_required_tests=test_score >= 0.5,
        covers_known_constraints=constraint_score >= 0.5,
        coverage_score=coverage_score,
        missing_elements=missing,
    )
