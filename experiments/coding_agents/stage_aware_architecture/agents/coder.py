"""Track 2 — Coder role. Present in every arm, including A_SINGLE.

Phase 2E, Task 2 CORRECTION: Phase 1's `run_coder` produced a patch from the
problem statement alone, with zero visibility into actual repository file
content -- explicitly flagged in that version's own docstring as an
unsolved dependency, and confirmed by Phase 2D's real smoke run (most
generated patches failed to apply -- malformed diffs or context that didn't
match the real files). `run_coder` now browses the real base_commit
checkout via the SAME repository tools (repo_tools.py) every arm's coder
gets, through the SAME agentic loop mechanics
(llm_client.call_with_tool_loop) -- no arm gets a richer toolset, a bigger
tool-call budget, or pre-injected file content another arm doesn't also get.

Phase 2F, Task 3 CORRECTION: Phase 2E's coder still had to manually
serialize an exact unified diff via a `patch` field on its submit tool --
real resmoke evidence showed only 1/10 runs producing a patch that applied,
despite 7/10 producing a non-empty one, i.e. the failure was in diff
SYNTAX, not in the coder's ability to identify a correct fix. The coder no
longer emits a patch at all: it makes its edits directly against the
writable coder workspace via repo_tools.replace_in_file/create_file, then
calls `finish_editing` (no patch field -- see _FINISH_TOOL below) once done.
The AUTHORITATIVE patch is computed by the caller (runners/arms.py) via
`RealSandboxRunner.capture_system_diff`, deterministically from the
workspace's real `git diff`, never from anything the model said. This
function's own return shape is otherwise unchanged (raw dict, usage,
tool_call_log) -- `raw` now carries only `implementation_notes`, no `patch`
key; the caller is responsible for merging in the system-generated diff
before constructing a CoderOutput.

`plan` and `requirement_analysis` are both `None` in A_SINGLE and populated
according to which stages precede the coder in B/C/D/E, exactly as before --
that dimension of "the five arms differ only in which reasoning stages are
present" is unaffected by this correction.

Phase 2E, Task 3 addition (workspace semantics corrected Phase 2F, Task 4):
`run_coder_revision` is the SECOND coder call in arms C/E, taking the
ORIGINAL task, legitimate upstream artifacts, the coder_v1 diff, and the
reviewer's critique -- and nothing else (never task.hidden, never any
evaluator-only content). It operates on the SAME `workspace` object
coder_v1 already edited (the caller passes the identical Path, never a
fresh checkout) -- so it may modify, extend, or revert coder_v1's real
file-level edits, exactly as a human addressing review feedback would keep
working in the same working tree rather than starting over. It has the SAME
repo-tool access as run_coder (no privilege asymmetry between v1 and
revision).

Phase 2G, Task 3 CORRECTION: Phase 2F's resmoke found that 6/6 completing
Mockito (Java) coder/coder_revision calls were TOOL_BUDGET_SATURATED --
independently, every one of them exhausted the (then) 8-turn budget purely
browsing (list_tree/read_file/search_code) and was mechanically forced to
finish_editing with zero edit attempts, never voluntarily concluding no
change was needed with turns to spare (see
runners/_diagnose_v2f_mockito_tool_budget.py's evidence). MAX_TOOL_ITERATIONS
below is raised from 8 to 12 as a result -- ONE shared constant, still used
identically by run_coder and run_coder_revision with no arm- or
language-specific override anywhere (see
tests/test_track2_phase2g.py::TestToolBudgetUniform). This is a budget
correction grounded in saturation evidence, not a tune-for-resolution-rate
change -- the smoke task's resolution outcome was never consulted in making
it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from experiments.coding_agents.stage_aware_architecture.agents.llm_client import call_with_tool_loop
from experiments.coding_agents.stage_aware_architecture.runners import repo_tools
from experiments.coding_agents.stage_aware_architecture.schema import (
    CoderOutput,
    PlannerOutput,
    RepoToolCall,
    RequirementAnalystOutput,
    ReviewerOutput,
    TaskVisible,
)

# Phase 2G, Task 3 -- the ONE shared repo-tool turn budget for every arm,
# every language, both coder and coder_revision. Raised from Phase 2E/2F's 8
# after real evidence (6/6 completing Mockito coder calls saturated the old
# budget purely browsing). No per-arm or per-task override exists anywhere
# in this codebase -- changing this constant changes the budget for every
# call site at once, which is the point.
#
# Phase 2H, Task 7 -- FROZEN. old_limit=8 (Phase 2E/2F) -> Phase 2F Mockito
# saturation diagnostic found 6/6 completing coder/coder_revision calls
# TOOL_BUDGET_SATURATED -> new_limit=12 (Phase 2G) -> Phase 2G's resmoke
# observed the first-ever successful Mockito edit (arm E's coder_v1 used
# only 8/12 turns and stopped voluntarily with budget to spare). This
# constant is not to be raised again based on future saturation or
# performance observations -- see methodology_manifest_v6.json's
# repo_tool_budget section and tests/test_track2_phase2h.py::
# TestFrozenToolBudget.
MAX_TOOL_ITERATIONS = 12

_FINISH_TOOL = {
    "name": "finish_editing",
    "description": (
        "Call this once you have made every file edit the fix requires, and not before. Do NOT include a diff "
        "or patch text -- the system captures your real file edits automatically from the workspace; any diff "
        "text you might write here is discarded, never evaluated."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "implementation_notes": {
                "type": "string",
                "description": "Brief notes on what you changed and why.",
            },
        },
        "required": [],
    },
}

_REPO_TOOLS_PREAMBLE = """You have access to repository tools for the REAL repository at its exact base commit: \
list_tree, read_file, and search_code for inspecting files, and replace_in_file / create_file for making the actual \
code change. Read a file with read_file before editing it -- replace_in_file requires old_text to match the \
existing file content EXACTLY and to occur exactly once in the file (add more surrounding lines if needed to make \
it unique), so guessing at content will fail. Make every edit the fix requires using these tools; you do not write \
or submit a diff yourself -- the system captures your real file changes automatically once you are done. Call \
finish_editing only after you have made every edit the fix requires."""

_BASE_PROMPT = """You are implementing a fix for a software engineering task.

Repository: {repository}
Language: {language}

Task:
{problem_statement}
"""

_WITH_REQUIREMENTS_SECTION = """
A requirement analyst identified these requirements:

Explicit:
{explicit}

Implicit (inferred, not stated outright):
{implicit}
"""

_WITH_PLAN_SECTION = """
An implementation plan has already been produced:

Steps:
{steps}

Files likely affected:
{files}

Tests required:
{tests}
"""

_CALL_TO_ACTION = """
Use the repository tools to inspect the real file(s) you need to change, make the edit(s) with replace_in_file / \
create_file, then call finish_editing."""


def _build_base_prompt(
    task: TaskVisible,
    *,
    plan: Optional[PlannerOutput],
    requirement_analysis: Optional[RequirementAnalystOutput],
) -> str:
    prompt = _REPO_TOOLS_PREAMBLE + "\n\n" + _BASE_PROMPT.format(
        repository=task.repository, language=task.language, problem_statement=task.problem_statement
    )
    if requirement_analysis is not None:
        prompt += _WITH_REQUIREMENTS_SECTION.format(
            explicit="\n".join(f"- {r}" for r in requirement_analysis.explicit()) or "(none)",
            implicit="\n".join(f"- {r}" for r in requirement_analysis.implicit()) or "(none)",
        )
    if plan is not None:
        prompt += _WITH_PLAN_SECTION.format(
            steps="\n".join(f"- {s}" for s in plan.actions()) or "(none)",
            files="\n".join(f"- {f}" for f in plan.files()) or "(none)",
            tests="\n".join(f"- {t}" for t in plan.tests()) or "(none)",
        )
    return prompt


def run_coder(
    task: TaskVisible,
    *,
    workspace: Path,
    plan: Optional[PlannerOutput] = None,
    requirement_analysis: Optional[RequirementAnalystOutput] = None,
    max_tool_iterations: int = MAX_TOOL_ITERATIONS,
) -> tuple[dict, dict, list[RepoToolCall]]:
    """Returns (raw, usage, tool_call_log). `raw` carries only
    `implementation_notes` (Phase 2F, Task 3 -- finish_editing has no patch
    field) -- the caller (arms.py) is responsible for calling
    `RealSandboxRunner.capture_system_diff(workspace, task.base_commit)`
    AFTER this returns and merging that diff in as `patch` before
    constructing/validating a CoderOutput, so a StructuredOutputAnomaly from
    THIS call still carries the accumulated tool_call_log via the caller's
    own exception handling."""
    prompt = _build_base_prompt(task, plan=plan, requirement_analysis=requirement_analysis) + _CALL_TO_ACTION

    def tool_executor(tool_name: str, tool_args: dict):
        return repo_tools.execute_tool(workspace, tool_name, tool_args)

    raw, usage, tool_call_log = call_with_tool_loop(
        system=None,
        initial_prompt=prompt,
        browsing_tools=repo_tools.TOOL_SCHEMAS,
        submit_tool=_FINISH_TOOL,
        tool_executor=tool_executor,
        stage="coder",
        max_iterations=max_tool_iterations,
    )
    return raw, usage, tool_call_log


_REVISION_CALL_TO_ACTION = """
Use the repository tools to make whatever changes address the reviewer's concerns -- you may modify, extend, or \
revert any of your own prior edits (the workspace still has them, exactly as you left them) using replace_in_file / \
create_file. If you believe the reviewer's concerns don't require any change, you may call finish_editing without \
making further edits -- your existing edits remain exactly as they are, since this is the SAME workspace, not a \
fresh one. Either way, call finish_editing when you are done; you do not write or submit a diff yourself."""

_REVISION_PROMPT_SECTION = """
The real diff of your own previous edits (coder_v1), captured directly from the workspace -- this is not something \
you wrote, it is the system's own record of what you actually changed:
{coder_v1_patch}

Implementation notes you gave for it:
{coder_v1_notes}

A reviewer examined that diff and raised the following:
{review_issues}

You are continuing in the SAME workspace you (coder_v1) already edited -- it still contains your prior changes. \
You are not starting from a clean checkout.
"""


def run_coder_revision(
    task: TaskVisible,
    *,
    workspace: Path,
    coder_v1: CoderOutput,
    review: ReviewerOutput,
    plan: Optional[PlannerOutput] = None,
    requirement_analysis: Optional[RequirementAnalystOutput] = None,
    max_tool_iterations: int = MAX_TOOL_ITERATIONS,
) -> tuple[dict, dict, list[RepoToolCall]]:
    """Phase 2E, Task 3 -- the second coder call in arms C/E. Receives the
    original task, legitimate upstream artifacts (plan/requirement_analysis,
    exactly as run_coder would for this arm), the coder_v1 diff, and the
    reviewer's critique -- and NOTHING else. No task.hidden field is
    referenced anywhere in this function's signature or body; it structurally
    cannot see the gold patch, test patch, or hidden requirements.

    Phase 2F, Task 4 CORRECTION: `workspace` is the SAME Path coder_v1 already
    edited (the caller, runners/arms.py, passes the identical materialized
    workspace -- never a fresh checkout for the revision), so this call's
    edits compose with coder_v1's real, already-applied file changes rather
    than starting over blind. Returns the same (raw, usage, tool_call_log)
    shape as run_coder -- `raw` carries only implementation_notes; the caller
    captures the cumulative post-revision diff the same way."""
    prompt = _build_base_prompt(task, plan=plan, requirement_analysis=requirement_analysis)
    prompt += _REVISION_PROMPT_SECTION.format(
        coder_v1_patch=coder_v1.patch,
        coder_v1_notes=coder_v1.implementation_notes or "(none provided)",
        review_issues="\n".join(f"- {issue}" for issue in review.issues) or "(no issues raised)",
    )
    prompt += _REVISION_CALL_TO_ACTION

    def tool_executor(tool_name: str, tool_args: dict):
        return repo_tools.execute_tool(workspace, tool_name, tool_args)

    raw, usage, tool_call_log = call_with_tool_loop(
        system=None,
        initial_prompt=prompt,
        browsing_tools=repo_tools.TOOL_SCHEMAS,
        submit_tool=_FINISH_TOOL,
        tool_executor=tool_executor,
        stage="coder_revision",
        max_iterations=max_tool_iterations,
    )
    return raw, usage, tool_call_log
