"""Track 2 — RequirementAnalyst role. Present only in arms D and E.

Signature takes ONLY a `TaskVisible` — structurally cannot receive hidden
ground truth (TaskHidden is a different type, never passed here), and this is
the first stage in any pipeline that includes it, so there is no upstream
artifact to receive either.

Phase 2E, Task 5 CORRECTION: the tool schema below is FLATTENED to one
`items: list[str]` field (each item tagged 'EXPLICIT | ...', 'IMPLICIT | ...',
'ASSUMPTION | ...', or 'UNCERTAINTY | ...') instead of 4 parallel array
fields. Phase 2D's real smoke run showed a 100% ValidationError rate (4/4
calls) on the 4-parallel-array shape -- content consistently landed in the
wrong field or arrived as literal '<parameter name="...">' text instead of a
JSON array. See schema.py's RequirementAnalystOutput and items_by_prefix.
"""
from __future__ import annotations

from experiments.coding_agents.stage_aware_architecture.agents.llm_client import call_with_tool, validate_or_raise
from experiments.coding_agents.stage_aware_architecture.schema import (
    RequirementAnalystOutput,
    TaskVisible,
)

_TOOL = {
    "name": "submit_requirement_analysis",
    "description": (
        "Submit a structured requirement analysis for a coding task before any "
        "implementation planning begins."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Each entry tagged with exactly one category prefix followed by ' | ' and the "
                    "content: 'EXPLICIT | ...' for requirements plainly stated in the task text; "
                    "'IMPLICIT | ...' for requirements the task implies but does not state outright "
                    "(e.g. 'the same validation must apply to related X, not just the one Y named in "
                    "the report', or 'existing behavior for case Z must not regress'); "
                    "'ASSUMPTION | ...' for assumptions you are making where the task is ambiguous; "
                    "'UNCERTAINTY | ...' for open questions you could not resolve from the task text "
                    "alone. Put every entry in this ONE list -- do not create separate fields."
                ),
            },
        },
        "required": ["items"],
    },
}

_PROMPT_TEMPLATE = """You are a requirement analyst reviewing a software engineering task before any \
implementation planning begins. Your job is to identify not just what is explicitly asked for, but what \
is implied and would be necessary for a genuinely correct, non-regressing fix — the kind of thing an \
experienced engineer would infer even though the task text does not spell it out.

Repository: {repository}
Language: {language}

Task:
{problem_statement}

Call submit_requirement_analysis with a single "items" list. Tag every entry with its category prefix \
('EXPLICIT | ', 'IMPLICIT | ', 'ASSUMPTION | ', or 'UNCERTAINTY | ') followed by the content. Be specific — \
vague entries like "handle edge cases" are not useful; name the actual behavior, file, or scenario you \
believe is implicated."""


def run_requirement_analyst(
    task: TaskVisible, *, capture_usage: bool = True
) -> tuple[RequirementAnalystOutput, dict]:
    prompt = _PROMPT_TEMPLATE.format(
        repository=task.repository, language=task.language, problem_statement=task.problem_statement
    )
    raw, usage = call_with_tool(system=None, prompt=prompt, tool=_TOOL, capture_usage=capture_usage)
    return validate_or_raise(RequirementAnalystOutput, raw, usage, "requirement_analyst"), usage
