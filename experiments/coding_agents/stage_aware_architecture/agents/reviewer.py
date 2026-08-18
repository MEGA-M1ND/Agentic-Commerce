"""Track 2 — Reviewer role. Present only in arms C and E.

Receives the coder_v1 patch plus whatever upstream artifacts preceded it in
that arm (plan always; requirement analysis only in E). Critically, the
reviewer's assessment is the REVIEWER'S OWN, from the visible task and
upstream artifacts — it never sees the hidden implicit_requirements ground
truth (TaskHidden), which would turn "did the reviewer catch a miss" into
"was the reviewer handed the answer." The evaluator
(evaluators/requirement_recovery.py) is what compares recovered
requirements against hidden ground truth, as a separate, later step outside
this LLM call entirely.

Phase 2E, Task 3 CORRECTION: the reviewer is still critique-only (no patch
field here, by design -- it never emits code directly). What changed is
DOWNSTREAM: `agents/coder.py::run_coder_revision` now receives this
critique and produces the patch that actually gets evaluated (see
runners/arms.py). Previously (Phase 1/2D), this critique had no mechanism to
affect the evaluated patch at all.

Phase 2E, Task 5 CORRECTION: the tool schema below is FLATTENED to one
`issues: list[str]` field (each item tagged 'REQUIREMENT_MISS | ...',
'REGRESSION | ...', or 'IMPLEMENTATION_BUG | ...') instead of 4 parallel
array fields -- same rationale and evidence as requirement_analyst.py.
"""
from __future__ import annotations

from typing import Optional

from experiments.coding_agents.stage_aware_architecture.agents.llm_client import call_with_tool, validate_or_raise
from experiments.coding_agents.stage_aware_architecture.schema import (
    CoderOutput,
    PlannerOutput,
    RequirementAnalystOutput,
    ReviewerOutput,
    TaskVisible,
)

_TOOL = {
    "name": "submit_review",
    "description": "Submit a code review of a proposed patch for a coding task.",
    "input_schema": {
        "type": "object",
        "properties": {
            "issues": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Each entry tagged with exactly one category prefix followed by ' | ' and the "
                    "content: 'REQUIREMENT_MISS | ...' for a requirement you believe the patch does not "
                    "fully address; 'REGRESSION | ...' for a risk that existing, currently-working "
                    "behavior could break; 'IMPLEMENTATION_BUG | ...' for a concrete defect in the patch "
                    "itself (wrong logic, syntax problem, edge case not handled). Be specific and, where "
                    "possible, actionable enough that another engineer could act on the entry directly. "
                    "Put every entry in this ONE list -- do not create separate fields. Empty list if you "
                    "have no concerns."
                ),
            },
        },
        "required": ["issues"],
    },
}

_BASE_PROMPT = """You are reviewing a proposed patch for a software engineering task.

Repository: {repository}
Language: {language}

Task:
{problem_statement}

Proposed patch:
{patch}

Implementation notes from the author:
{implementation_notes}
"""

_WITH_REQUIREMENTS_SECTION = """
A requirement analyst identified these requirements before implementation:

Explicit:
{explicit}

Implicit (inferred, not stated outright):
{implicit}
"""

_WITH_PLAN_SECTION = """
The implementation plan that was followed:

Steps:
{steps}

Tests required:
{tests}
"""

_CALL_TO_ACTION = """
Call submit_review with a single "issues" list, tagging every entry with its category prefix \
('REQUIREMENT_MISS | ', 'REGRESSION | ', or 'IMPLEMENTATION_BUG | ') followed by the content."""


def run_reviewer(
    task: TaskVisible,
    *,
    code: CoderOutput,
    plan: Optional[PlannerOutput] = None,
    requirement_analysis: Optional[RequirementAnalystOutput] = None,
    capture_usage: bool = True,
) -> tuple[ReviewerOutput, dict]:
    prompt = _BASE_PROMPT.format(
        repository=task.repository,
        language=task.language,
        problem_statement=task.problem_statement,
        patch=code.patch,
        implementation_notes=code.implementation_notes or "(none provided)",
    )
    if requirement_analysis is not None:
        prompt += _WITH_REQUIREMENTS_SECTION.format(
            explicit="\n".join(f"- {r}" for r in requirement_analysis.explicit()) or "(none)",
            implicit="\n".join(f"- {r}" for r in requirement_analysis.implicit()) or "(none)",
        )
    if plan is not None:
        prompt += _WITH_PLAN_SECTION.format(
            steps="\n".join(f"- {s}" for s in plan.actions()) or "(none)",
            tests="\n".join(f"- {t}" for t in plan.tests()) or "(none)",
        )
    prompt += _CALL_TO_ACTION

    raw, usage = call_with_tool(system=None, prompt=prompt, tool=_TOOL, capture_usage=capture_usage)
    return validate_or_raise(ReviewerOutput, raw, usage, "reviewer"), usage
