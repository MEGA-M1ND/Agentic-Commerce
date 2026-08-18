"""Track 2 — Planner role. Present in arms B, C, D, E.

`requirement_analysis` is `None` in B/C (no RequirementAnalyst stage upstream)
and populated in D/E. This is the ONLY upstream input the signature accepts
besides the task itself — the planner cannot receive a Reviewer's output
(reviewer always runs after the coder) or any hidden ground truth. This
signature shape is what the "planner receives only legitimate upstream
information" test checks structurally.

Phase 2F, Task 6 CORRECTION: flattened from 4 fields (3 parallel arrays plus
a dict-valued requirement_to_plan_mapping) to ONE tagged list, same rationale
and mechanism as requirement_analyst.py/reviewer.py's Phase 2E flattening.
Phase 2E's resmoke showed 3 structured-output anomalies, all in this stage,
while the two already-flattened schemas showed 0 -- see schema.py's
PlannerOutput docstring for the full evidence caveat. Tag vocabulary:
FILE | ACTION | TEST | CONSTRAINT.
"""
from __future__ import annotations

from typing import Optional

from experiments.coding_agents.stage_aware_architecture.agents.llm_client import call_with_tool, validate_or_raise
from experiments.coding_agents.stage_aware_architecture.schema import (
    PlannerOutput,
    RequirementAnalystOutput,
    TaskVisible,
)

_TOOL = {
    "name": "submit_plan",
    "description": "Submit an implementation plan for a coding task before writing any code.",
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Each entry tagged with exactly one category prefix followed by ' | ' and the content: "
                    "'FILE | ...' for a file you expect to touch; 'ACTION | ...' for a concrete implementation "
                    "step; 'TEST | ...' for a test you expect to add or that should pass; 'CONSTRAINT | ...' for "
                    "a behavioral constraint or requirement your plan is specifically addressing. Put every entry "
                    "in this ONE list -- do not create separate fields."
                ),
            },
        },
        "required": ["items"],
    },
}

_BASE_PROMPT = """You are planning an implementation for a software engineering task. Do not write code yet \
— produce a concrete implementation plan.

Repository: {repository}
Language: {language}

Task:
{problem_statement}
"""

_WITH_REQUIREMENTS_SECTION = """
A requirement analyst has already reviewed this task and identified the following. Use this analysis as \
input to your plan — your requirement_to_plan_mapping should address these where you agree they are necessary:

Explicit requirements:
{explicit}

Inferred implicit requirements:
{implicit}

Assumptions made:
{assumptions}
"""

_CALL_TO_ACTION = """
Call submit_plan with a single "items" list. Tag every entry with its category prefix \
('FILE | ', 'ACTION | ', 'TEST | ', or 'CONSTRAINT | ') followed by the content -- concrete implementation steps \
as ACTION entries, files you expect to touch as FILE entries, tests required as TEST entries, and any requirement \
or behavioral constraint your plan specifically addresses as a CONSTRAINT entry."""


def run_planner(
    task: TaskVisible,
    *,
    requirement_analysis: Optional[RequirementAnalystOutput] = None,
    capture_usage: bool = True,
) -> tuple[PlannerOutput, dict]:
    prompt = _BASE_PROMPT.format(
        repository=task.repository, language=task.language, problem_statement=task.problem_statement
    )
    if requirement_analysis is not None:
        prompt += _WITH_REQUIREMENTS_SECTION.format(
            explicit="\n".join(f"- {r}" for r in requirement_analysis.explicit()) or "(none)",
            implicit="\n".join(f"- {r}" for r in requirement_analysis.implicit()) or "(none)",
            assumptions="\n".join(f"- {a}" for a in requirement_analysis.assumptions()) or "(none)",
        )
    prompt += _CALL_TO_ACTION

    raw, usage = call_with_tool(system=None, prompt=prompt, tool=_TOOL, capture_usage=capture_usage)
    return validate_or_raise(PlannerOutput, raw, usage, "planner"), usage
